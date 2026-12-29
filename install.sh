#!/bin/bash

red='\033[0;31m'
green='\033[0;32m'
yellow='\033[0;33m'
plain='\033[0m'

cur_dir=$(pwd)
use_defaults=false
username_param=""
password_param=""
port_param=""

# Parse input arguments
for arg in "$@"; do
    case $arg in
        --default)
            use_defaults=true
            ;;
        --username=*)
            username_param="${arg#*=}"
            ;;
        --password=*)
            password_param="${arg#*=}"
            ;;
        --port=*)
            port_param="${arg#*=}"
            ;;
        *)
            echo -e "${red}Unknown option: $arg${plain}"
            exit 1
            ;;
    esac
done

# Check root
[[ $EUID -ne 0 ]] && echo -e "${red}Fatal error: ${plain} Please run this script with root privilege \n" && exit 1

# Check OS and set release variable
if [[ -f /etc/os-release ]]; then
    source /etc/os-release
    release=$ID
else
    echo "Failed to check the system OS, please contact the author!" >&2
    exit 1
fi
echo "The OS release is: $release"

# Only install what is missing; never upgrade the whole system
install_dependencies() {
    if command -v git > /dev/null && command -v curl > /dev/null && command -v jq > /dev/null \
        && python3 -c 'import venv, ensurepip' 2> /dev/null; then
        echo -e "${green}System packages are already installed.${plain}"
        return
    fi

    case "${release}" in
    ubuntu | debian)
        apt-get update && apt-get install -y --no-install-recommends git ca-certificates python3-venv curl jq
        ;;
    centos | almalinux | rocky | oracle)
        yum install -y git python3 curl jq
        ;;
    fedora)
        dnf install -y git python3 curl jq
        ;;
    arch | manjaro)
        pacman -S --noconfirm --needed git python curl jq || pacman -Syu --noconfirm --needed git python curl jq
        ;;
    opensuse-tumbleweed)
        zypper install -y git python3 curl jq
        ;;
    *)
        echo -e "${red}Your operating system is not supported by this script.${plain}\n"
        echo "Please ensure you are using one of the following supported operating systems:"
        echo "- Ubuntu"
        echo "- Debian"
        echo "- CentOS"
        echo "- Fedora"
        echo "- Arch Linux"
        echo "- Manjaro"
        echo "- OpenSUSE Tumbleweed"
        exit 1
        ;;
    esac || exit 1
}

port_in_use() {
    if command -v ss > /dev/null; then
        [[ -n $(ss -ltnH "sport = :$1") ]]
    else
        (exec 3<> "/dev/tcp/127.0.0.1/$1") 2> /dev/null
    fi
}

get_user_input() {
    local default_username=$(jq -r '.username' config.json)
    local default_password=$(jq -r '.password' config.json)
    local default_port=$(jq -r '.port' config.json)

    if [[ "$use_defaults" == true ]]; then
        username=${username_param:-$default_username}
        password=${password_param:-$default_password}
        port=${port_param:-$default_port}
    else
        username=${username_param:-$default_username}
        password=${password_param:-$default_password}
        port=${port_param:-$default_port}

        # If no username is passed via argument, prompt the user
        if [[ -z "$username_param" ]]; then
            read -p "Enter username [default: ${default_username}]: " username
            username=${username:-$default_username}
        fi

        # If no password is passed via argument, prompt the user
        if [[ -z "$password_param" ]]; then
            read -p "Enter password [default: ${default_password}]: " password
            password=${password:-$default_password}
        fi

        # If no port is passed via argument, prompt the user
        if [[ -z "$port_param" ]]; then
            while true; do
                read -p "Enter port [default: ${default_port}]: " port
                port=${port:-$default_port}

                if [[ ! $port =~ ^[0-9]+$ ]]; then
                    echo -e "${red}Invalid port number. Please enter a valid number.${plain}"
                    continue
                fi

                if port_in_use "$port"; then
                    echo -e "${red}Port ${port} is in use. Please enter another port.${plain}"
                else
                    break
                fi
            done
        fi
    fi

    # Never install with the publicly known default password
    if [[ "$password" == "12345" ]]; then
        password=$(head -c 512 /dev/urandom | tr -dc 'A-Za-z0-9' | head -c 16)
        echo -e "${yellow}A random password was generated: ${password}${plain}"
    fi

    jq --arg username "$username" --arg password "$password" --arg port "$port" \
       '.username=$username | .password=$password | .port=$port' config.json > config.tmp && mv config.tmp config.json
    chmod 600 config.json
}

install_file_manager() {
    # Clone the repository
    cd /usr/local/
    local backup_dir=""
    if [[ -d "File-Manager" ]]; then
        # Keep the old installation: it holds the settings and the shared links
        backup_dir="/usr/local/File-Manager.backup-$(date +%Y%m%d-%H%M%S)"
        echo -e "${yellow}File-Manager directory already exists. Moving it to ${backup_dir}${plain}"
        systemctl stop file-manager.service 2>/dev/null
        mv File-Manager "$backup_dir" || exit 1
        chmod 700 "$backup_dir"
    fi

    echo -e "${green}Cloning the File-Manager repository...${plain}"
    if ! git clone --depth 1 https://github.com/AbolDev/File-Manager.git; then
        echo -e "${red}Cloning failed.${plain}"
        if [[ -n "$backup_dir" ]]; then
            rm -rf /usr/local/File-Manager
            mv "$backup_dir" /usr/local/File-Manager
            systemctl start file-manager.service
        fi
        exit 1
    fi
    cd File-Manager

    # Bring back the settings and shared links of the previous installation
    if [[ -n "$backup_dir" && -f "$backup_dir/config.json" ]]; then
        cp "$backup_dir/config.json" config.json
    else
        cp config.default.json config.json
    fi
    if [[ -n "$backup_dir" && -f "$backup_dir/file-manager.db" ]]; then
        cp "$backup_dir/file-manager.db" file-manager.db
        chmod 600 file-manager.db
    fi
    chmod 600 config.json

    # Ask the questions first, so nobody has to wait for the downloads
    echo -e "${green}Configuring File Manager...${plain}"
    get_user_input

    # Reuse the environment of the previous installation if it still works
    if [[ -n "$backup_dir" && -d "$backup_dir/myenv" ]] && "$backup_dir/myenv/bin/python3" -c '' 2> /dev/null; then
        mv "$backup_dir/myenv" myenv
    fi

    # Set up virtual environment
    echo -e "${green}Setting up virtual environment...${plain}"
    python3 -m venv myenv
    source myenv/bin/activate
    # Left over from older versions; it breaks the terminal's WebSocket
    pip uninstall -y --disable-pip-version-check gevent-websocket > /dev/null 2>&1

    # Install the required dependencies
    echo -e "${green}Installing dependencies...${plain}"
    if ! pip install --disable-pip-version-check --prefer-binary -r requirements.txt; then
        echo -e "${red}Installing the dependencies failed. Run the installer again.${plain}"
        exit 1
    fi
}

create_systemd_service() {
    echo -e "${green}Creating systemd service for File Manager...${plain}"
    
    # Create the systemd service file
    cat <<EOF > /etc/systemd/system/file-manager.service
[Unit]
Description=File Manager Service
After=network.target

[Service]
Type=simple
User=root
WorkingDirectory=/usr/local/File-Manager
ExecStart=/usr/local/File-Manager/myenv/bin/python3 /usr/local/File-Manager/app.py
Restart=on-failure

[Install]
WantedBy=multi-user.target
EOF

    # Reload systemd, enable and start the service
    systemctl daemon-reload
    systemctl enable file-manager.service
    systemctl restart file-manager.service

    echo -e "${green}File Manager service created and enabled to start on boot.${plain}"
}

create_file_manager_command() {
    echo -e "${green}Creating 'file-manager' command...${plain}"

    # The menu lives in the installation folder, so updates reach it too
    cat <<'EOF' > /usr/local/bin/file-manager
#!/bin/bash
exec bash /usr/local/File-Manager/file-manager.sh "$@"
EOF
    chmod +x /usr/local/bin/file-manager

    echo -e "${green}Command 'file-manager' created successfully. You can now run 'file-manager' to access the management menu.${plain}"
}

show_result() {
    local server_ip
    server_ip=$(curl -s --max-time 5 ifconfig.me)
    echo -e "${green}File Manager installation finished, it is up and running now...${plain}"
    local protocol=http
    [[ -n $(jq -r '.ssl_cert // empty' /usr/local/File-Manager/config.json) ]] && protocol=https
    echo -e "Open your web browser and navigate to ${protocol}://${server_ip:-<server_ip>}:${port} to access the application."
}

echo -e "${green}Running...${plain}"
install_dependencies
install_file_manager
create_systemd_service
create_file_manager_command
show_result
