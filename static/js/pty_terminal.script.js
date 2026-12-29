const term = new Terminal({ cursorBlink: true, fontSize: 14, scrollback: 5000 });
const fit = new FitAddon.FitAddon();
term.loadAddon(fit);
term.open(document.getElementById('terminal'));
fit.fit();
term.focus();

const socket = io();
const size = () => ({ rows: term.rows, cols: term.cols });
let ended = false;

socket.on('connect', () => {
    ended = false;
    term.reset();
    socket.emit('pty_start', size());
});
socket.on('pty_output', message => term.write(message.data));
socket.on('pty_exit', () => {
    ended = true;
    term.write('\r\n[The shell has ended. Press Enter to start a new one.]\r\n');
});
term.onData(data => {
    if (!ended) {
        socket.emit('pty_input', { data: data });
    } else if (data === '\r') {
        ended = false;
        term.reset();
        socket.emit('pty_start', size());
    }
});
term.onResize(() => socket.emit('pty_resize', size()));
window.addEventListener('resize', () => fit.fit());
document.querySelectorAll('#keys button').forEach(button => {
    button.addEventListener('click', () => {
        socket.emit('pty_input', { data: button.dataset.key });
        term.focus();
    });
});
