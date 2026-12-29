#!/bin/bash
# Management menu of File Manager. Run "file-manager help" for the commands.

app_dir="/usr/local/File-Manager"
config_file="$app_dir/config.json"
db_file="$app_dir/file-manager.db"
service="file-manager.service"
service_file="/etc/systemd/system/$service"
command_file="/usr/local/bin/file-manager"
raw_url="https://raw.githubusercontent.com/AbolDev/File-Manager/main"

red='\033[0;31m'
green='\033[0;32m'
yellow='\033[0;33m'
plain='\033[0m'

ok()   { echo -e "${green}$*${plain}"; }
warn() { echo -e "${yellow}$*${plain}"; }
fail() { echo -e "${red}$*${plain}"; }

get_config() { jq -r ".$1" "$config_file"; }

# set_config <key> <value>: the file holds the password, so it stays private
set_config() {
    local tmp
    tmp=$(mktemp "$config_file.XXXXXX") || return 1
    if jq --arg value "$2" ".$1=\$value" "$config_file" > "$tmp"; then
        chmod 600 "$tmp" && mv "$tmp" "$config_file"
    else
        rm -f "$tmp"
        return 1
    fi
}

confirm() {
    local answer
    read -r -p "$1 [y/N]: " answer
    [[ "$answer" =~ ^[Yy]$ ]]
}

port_in_use() {
    if command -v ss > /dev/null; then
        [[ -n $(ss -ltnH "sport = :$1") ]]
    else
        (exec 3<> "/dev/tcp/127.0.0.1/$1") 2> /dev/null
    fi
}

service_state() {
    if systemctl is-active --quiet "$service"; then
        echo -e "${green}Running${plain}"
    else
        echo -e "${red}Stopped${plain}"
    fi
}

start_app()   { systemctl start "$service"   && ok "File Manager started."   || fail "Could not start. See the logs."; }
stop_app()    { systemctl stop "$service"    && ok "File Manager stopped."   || fail "Could not stop."; }
restart_app() { systemctl restart "$service" && ok "File Manager restarted." || fail "Could not restart. See the logs."; }

show_status() {
    echo -e "Status:    $(service_state)"
    echo "Autostart: $(systemctl is-enabled "$service" 2> /dev/null)"
    echo "Version:   $(cat "$app_dir/VERSION")"
    echo "Username:  $(get_config username)"
    echo "Port:      $(get_config port)"
    local ip
    ip=$(hostname -I 2> /dev/null | awk '{print $1}')
    echo "Address:   http://${ip:-<server_ip>}:$(get_config port)"
}

show_logs() {
    journalctl -u "$service" -n 50 --no-pager
    if confirm "Follow new log lines? (Ctrl+C to quit)"; then
        journalctl -u "$service" -n 0 -f
    fi
}

toggle_autostart() {
    if systemctl is-enabled --quiet "$service"; then
        systemctl disable "$service" && ok "Autostart disabled."
    else
        systemctl enable "$service" && ok "Autostart enabled."
    fi
}

change_username() {
    local value
    read -r -p "New username: " value
    [[ -z "$value" ]] && { warn "Nothing changed."; return; }
    set_config username "$value" && ok "Username changed. Everyone has to log in again."
}

change_password() {
    local value again
    read -r -s -p "New password (empty for a random one): " value
    echo
    if [[ -z "$value" ]]; then
        value=$(head -c 512 /dev/urandom | tr -dc 'A-Za-z0-9' | head -c 16)
        echo "Generated password: $value"
    else
        read -r -s -p "Repeat the password: " again
        echo
        [[ "$value" != "$again" ]] && { fail "The passwords do not match."; return; }
        [[ ${#value} -lt 8 ]] && { fail "Use at least 8 characters."; return; }
    fi
    set_config password "$value" && ok "Password changed. Everyone has to log in again."
}

show_password() {
    confirm "Show the password on screen?" && echo "Password: $(get_config password)"
}

change_port() {
    local value
    read -r -p "New port: " value
    if [[ ! "$value" =~ ^[0-9]{1,5}$ ]] || (( 10#$value < 1 || 10#$value > 65535 )); then
        fail "Enter a number between 1 and 65535."
        return
    fi
    if port_in_use "$value"; then
        fail "Port $value is in use."
        return
    fi
    set_config port "$value" && restart_app && warn "Remember to open port $value in your firewall."
}

# Copy the settings and shared links to a private folder under /root
backup_data() {
    local target
    target=$(mktemp -d "/root/file-manager-data-$(date +%Y%m%d-%H%M%S)-XXXX") \
        && cp "$config_file" "$target/" || { fail "Backup failed."; return 1; }
    if [[ -f "$db_file" ]]; then
        cp "$db_file" "$target/" || { fail "Backup failed."; return 1; }
    fi
    ok "Settings and shared links saved in $target"
}

update_app() {
    local latest current installer
    current=$(cat "$app_dir/VERSION")
    latest=$(curl -fsS --max-time 10 "$raw_url/VERSION") || { fail "Could not check for updates."; return; }
    echo "Installed: $current, latest: $latest"
    if [[ "$current" == "$latest" ]]; then
        confirm "Already up to date. Reinstall anyway?" || return
    else
        confirm "Update now?" || return
    fi
    installer=$(mktemp) || return
    if curl -fsSL --max-time 30 "$raw_url/install.sh" -o "$installer"; then
        bash "$installer" --default
        local result=$?
        rm -f "$installer"
        exit $result
    fi
    rm -f "$installer"
    fail "Could not download the installer."
}

delete_old_backups() {
    local backups=()
    local dir
    for dir in "$app_dir".backup-*; do
        [[ -d "$dir" ]] && backups+=("$dir")
    done
    [[ ${#backups[@]} -eq 0 ]] && { warn "There are no old installations."; return; }
    du -sh "${backups[@]}"
    confirm "Delete these old installations?" || return
    rm -rf -- "${backups[@]}" && ok "Deleted."
}

uninstall_app() {
    local answer
    warn "This removes File Manager, its service and this command."
    warn "Everything inside $app_dir is deleted. Your other files are not touched."
    read -r -p "Type 'delete' to continue: " answer
    [[ "$answer" != "delete" ]] && { warn "Cancelled."; return; }

    if confirm "Keep a copy of the settings and shared links?"; then
        backup_data || return
    fi

    systemctl stop "$service" 2> /dev/null
    systemctl disable "$service" 2> /dev/null
    rm -f "$service_file"
    systemctl daemon-reload
    rm -rf -- "$app_dir"
    rm -f "$command_file"
    ok "File Manager was removed."
    if compgen -G "$app_dir.backup-*" > /dev/null; then
        warn "Older installations are still in $app_dir.backup-*"
    fi
    exit 0
}

show_help() {
    cat <<HELP
Usage: file-manager [command]

Without a command the menu is shown.
  start, stop, restart, status, logs, update, backup, uninstall
HELP
}

show_menu() {
    echo ""
    echo -e "File Manager: $(service_state)   (version $(cat "$app_dir/VERSION"), port $(get_config port))"
    echo ""
    echo "  1) Start                 8) Change port"
    echo "  2) Stop                  9) Enable/disable autostart"
    echo "  3) Restart              10) Update"
    echo "  4) Status and address   11) Back up settings and links"
    echo "  5) Logs                 12) Delete old installations"
    echo "  6) Change username      13) Show password"
    echo "  7) Change password      14) Uninstall"
    echo "  0) Exit"
    echo ""
}

main() {
    [[ $EUID -ne 0 ]] && { fail "Run this command as root: sudo file-manager"; exit 1; }
    [[ -f "$config_file" ]] || { fail "File Manager is not installed in $app_dir."; exit 1; }

    case "$1" in
        "") ;;
        start) start_app; return ;;
        stop) stop_app; return ;;
        restart) restart_app; return ;;
        status) show_status; return ;;
        logs) show_logs; return ;;
        update) update_app; return ;;
        backup) backup_data; return ;;
        uninstall) uninstall_app; return ;;
        help | -h | --help) show_help; return ;;
        *) show_help; return 1 ;;
    esac

    local option
    while true; do
        show_menu
        read -r -p "Choose an option: " option || exit 0
        case "$option" in
            1) start_app ;;
            2) stop_app ;;
            3) restart_app ;;
            4) show_status ;;
            5) show_logs ;;
            6) change_username ;;
            7) change_password ;;
            8) change_port ;;
            9) toggle_autostart ;;
            10) update_app ;;
            11) backup_data ;;
            12) delete_old_backups ;;
            13) show_password ;;
            14) uninstall_app ;;
            0) exit 0 ;;
            *) warn "Invalid option." ;;
        esac
    done
}

main "$@"
