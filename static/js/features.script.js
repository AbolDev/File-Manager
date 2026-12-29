if (localStorage.getItem('darkMode') === 'true') {
    document.body.classList.add('dark-mode');
}
document.getElementById('theme-toggle').addEventListener('click', function () {
    localStorage.setItem('darkMode', document.body.classList.toggle('dark-mode'));
});
document.querySelectorAll('[data-confirm]').forEach(function (button) {
    button.addEventListener('click', function (event) {
        if (!confirm(button.dataset.confirm)) {
            event.preventDefault();
        }
    });
});
