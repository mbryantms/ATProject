// XHR exposes byte progress on the same multipart endpoint as fetch.
export async function sendUpload(url, form, token, label, container) {
  const headers = { 'X-CSRFToken': token };
  if (location.protocol === 'file:') {
    return fetch(url, { method: 'POST', headers, body: form });
  }
  const line = document.createElement('div');
  line.className = 'op-upload';
  const status = document.createElement('span');
  status.textContent = label;
  const bar = document.createElement('progress');
  bar.max = 100;
  bar.setAttribute('aria-label', label);
  const cancel = document.createElement('button');
  cancel.type = 'button';
  cancel.textContent = 'Cancel';
  line.append(status, bar, cancel);
  let host = container || document.querySelector('.op-uploads');
  if (!host) {
    host = document.createElement('div');
    host.className = 'op-uploads';
    host.setAttribute('role', 'status');
    document.body.appendChild(host);
  }
  host.appendChild(line);
  try {
    return await new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open('POST', url);
      xhr.setRequestHeader('X-CSRFToken', token);
      cancel.onclick = () => xhr.abort();
      xhr.upload.onprogress = (event) => {
        if (!event.lengthComputable) return;
        bar.value = Math.floor((100 * event.loaded) / event.total);
        status.textContent = label + ' · ' + bar.value + '%';
      };
      xhr.upload.onload = () => {
        status.textContent = label + ' · Processing…';
        cancel.hidden = true;
      };
      xhr.onload = () => {
        if (
          xhr.status === 200 &&
          !xhr.getResponseHeader('Content-Type')?.includes('application/json')
        ) {
          reject(new Error('Unexpected response. Check your admin session.'));
          return;
        }
        resolve(new Response(xhr.responseText || null, { status: xhr.status }));
      };
      xhr.onerror = () =>
        reject(new Error('Connection lost. Check the library before retrying.'));
      xhr.onabort = () => reject(new Error('Upload canceled.'));
      xhr.timeout = 600000;
      xhr.ontimeout = () =>
        reject(new Error('Upload timed out. Check the library before retrying.'));
      xhr.send(form);
    });
  } finally {
    line.remove();
    if (!container && !host.childElementCount) host.remove();
  }
}
