// Uploads files in pieces. After a failure it asks the server how much arrived and continues from there.
(function () {
    const CHUNK = 4 * 1024 * 1024;
    const RETRIES = 5;
    const { folder, checkUrl } = window.uploader;
    const dropZone = document.getElementById('dropZone');
    const input = document.getElementById('fileInput');
    const list = document.getElementById('progressBars');
    let queue = Promise.resolve();

    const wait = ms => new Promise(resolve => setTimeout(resolve, ms));

    async function request(url, options) {
        const response = await fetch(url, Object.assign({ credentials: 'same-origin' }, options));
        const body = await response.json();
        return { status: response.status, body: body };
    }

    function addBar(name) {
        const box = document.createElement('div');
        box.className = 'mb-3';
        const title = document.createElement('p');
        title.className = 'mb-1';
        title.textContent = name;
        const progress = document.createElement('div');
        progress.className = 'progress';
        const bar = document.createElement('div');
        bar.className = 'progress-bar progress-bar-striped';
        progress.appendChild(bar);
        box.append(title, progress);
        list.appendChild(box);
        return {
            show(done, total) {
                const percent = total ? Math.floor(done * 100 / total) : 100;
                bar.style.width = percent + '%';
                bar.textContent = percent + '%';
            },
            finish(error) {
                bar.classList.add(error ? 'bg-danger' : 'bg-success');
                if (error) {
                    bar.style.width = '100%';
                    bar.textContent = error;
                }
            }
        };
    }

    async function upload(file, bar) {
        const details = { dir: folder, name: file.relativePath, size: file.size, modified: file.lastModified };
        let offset = null;
        let failures = 0;
        for (;;) {
            try {
                if (offset === null) {
                    const status = await request('/api/upload/status?' + new URLSearchParams(details));
                    if (!status.body.success) throw new Error(status.body.error);
                    offset = status.body.offset;
                }
                const form = new FormData();
                Object.entries(details).forEach(([key, value]) => form.append(key, value));
                form.append('offset', offset);
                form.append('chunk', file.slice(offset, offset + CHUNK), 'chunk');
                const result = await request('/api/upload/chunk', { method: 'POST', body: form });
                if (result.status === 409) {
                    offset = result.body.offset;
                    continue;
                }
                if (!result.body.success) throw new Error(result.body.error);
                offset = result.body.offset;
                failures = 0;
                bar.show(offset, file.size);
                if (result.body.done) return bar.finish();
            } catch (error) {
                if (++failures > RETRIES) return bar.finish(error.message + ' (choose the file again to continue)');
                offset = null;
                await wait(1000 * failures);
            }
        }
    }

    // One question per existing file: replace, skip, or replace all the rest
    function ask(path) {
        return new Promise(resolve => {
            const modal = $('#replaceModal');
            const answer = value => () => {
                modal.find('button').off('.upload');
                modal.one('hidden.bs.modal', () => resolve(value)).modal('hide');
            };
            $('#fileName').text(path.split('/').pop());
            $('#filePath').text(path);
            $('#replaceButton').on('click.upload', answer('replace'));
            $('#replaceAllButton').on('click.upload', answer('all'));
            $('#skipButton, #replaceModal .close').on('click.upload', answer('skip'));
            modal.modal({ backdrop: 'static', keyboard: false });
        });
    }

    async function send(files) {
        list.textContent = '';
        const response = await request(checkUrl, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ file_paths: files.map(file => file.relativePath) })
        });
        const existing = new Set(response.body.existing_files || []);
        let replaceAll = false;
        const chosen = [];
        for (const file of files) {
            if (existing.has(file.relativePath) && !replaceAll) {
                const answer = await ask(file.relativePath);
                if (answer === 'skip') continue;
                replaceAll = answer === 'all';
            }
            chosen.push(file);
        }
        const bars = chosen.map(file => addBar(file.relativePath));
        for (let i = 0; i < chosen.length; i++) {
            await upload(chosen[i], bars[i]);
        }
        input.value = '';
    }

    function start(files) {
        if (files.length) {
            queue = queue.then(() => send(files)).catch(error => alert('Upload failed: ' + error.message));
        }
    }

    async function walk(entry, prefix, files) {
        if (entry.isFile) {
            const file = await new Promise((resolve, reject) => entry.file(resolve, reject));
            file.relativePath = prefix + file.name;
            files.push(file);
        } else if (entry.isDirectory) {
            const reader = entry.createReader();
            for (;;) {   // a folder is listed in batches
                const entries = await new Promise((resolve, reject) => reader.readEntries(resolve, reject));
                if (!entries.length) break;
                for (const child of entries) await walk(child, prefix + entry.name + '/', files);
            }
        }
    }

    dropZone.addEventListener('click', () => input.click());
    ['dragover', 'dragleave', 'drop'].forEach(name => dropZone.addEventListener(name, event => {
        event.preventDefault();
        event.stopPropagation();
        dropZone.classList.toggle('dragover', name === 'dragover');
    }));
    dropZone.addEventListener('drop', async event => {
        // entries have to be taken before the first await
        const entries = Array.from(event.dataTransfer.items).map(item => item.webkitGetAsEntry()).filter(Boolean);
        const files = [];
        for (const entry of entries) await walk(entry, '', files);
        start(files);
    });
    input.addEventListener('change', () => {
        const files = Array.from(input.files);
        files.forEach(file => { file.relativePath = file.webkitRelativePath || file.name; });
        start(files);
    });
})();
