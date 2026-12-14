from __future__ import annotations
import os, time, threading
from flask import Flask, request, render_template_string, send_file
from io import BytesIO
from marketplace_processor import (
    MARKETPLACES, OUTPUT_LABEL_ONLY, OUTPUT_LABEL_INVOICE, OUTPUT_LABEL_INVOICE_SEPARATE,
    process_label_cropper, process_awb_paste, ProcessingError,
)

app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = 100 * 1024 * 1024
HTML = r'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Marketplace Label Manager</title><style>
:root{--ink:#152238;--muted:#667085;--purple:#6d28d9;--line:#e4e7ec;--bg:#f5f7fb}*{box-sizing:border-box}body{margin:0;background:var(--bg);font:15px/1.5 Arial,sans-serif;color:var(--ink)}header{background:linear-gradient(120deg,#211044,#6d28d9);color:white;padding:26px 22px}header .wrap,main{max-width:1050px;margin:auto}h1{margin:0;font-size:27px}header p{margin:6px 0 0;color:#e9ddff}.wrap{padding-left:16px;padding-right:16px}main{padding:24px 16px 40px}.tabs{display:flex;gap:10px;margin-bottom:18px}.tab{border:1px solid var(--line);background:white;padding:12px 18px;border-radius:12px;font-weight:700;cursor:pointer;flex:1}.tab.active{background:#ede9fe;border-color:#c4b5fd;color:#5b21b6}.card{background:white;border:1px solid var(--line);border-radius:18px;padding:22px;box-shadow:0 4px 18px #15223808}.grid{display:grid;grid-template-columns:1fr 1fr;gap:18px}.field{margin:15px 0}label{display:block;font-weight:700;margin-bottom:7px}select,input[type=file]{width:100%;padding:12px;border:1px solid #d0d5dd;border-radius:10px;background:white;font-size:15px}input[type=file]{padding:10px}.btn{background:var(--purple);color:white;border:0;border-radius:11px;padding:13px 18px;font-size:15px;font-weight:700;cursor:pointer;width:100%;margin-top:8px}.btn:hover{background:#5b21b6}.hint{color:var(--muted);font-size:13px}.notice{background:#f9f5ff;border:1px solid #e9d7fe;color:#5925a8;padding:12px 14px;border-radius:11px;margin:14px 0}.result{background:#ecfdf3;border:1px solid #abefc6;color:#067647;padding:14px;border-radius:12px;margin-bottom:18px}.error{background:#fef3f2;border:1px solid #fecdca;color:#b42318;padding:14px;border-radius:12px;margin-bottom:18px}.hidden{display:none!important}footer{text-align:center;color:var(--muted);font-size:12px;margin-top:22px}.download-actions{display:flex;gap:12px;margin-top:12px;flex-wrap:wrap}.download-btn{display:inline-flex;align-items:center;justify-content:center;text-decoration:none;width:auto;min-width:190px;margin:0}.invoice-btn{background:#344054}.invoice-btn:hover{background:#1d2939}@media(max-width:700px){.grid{grid-template-columns:1fr}header{padding:22px 14px}h1{font-size:23px}.card{padding:16px}.tabs{flex-direction:column}}
</style></head><body><header><div class="wrap"><h1>Marketplace Label Manager</h1><p>Amazon · Flipkart · Meesho — secure, temporary PDF processing</p></div></header><main>
{% if error %}<div class="error"><b>Process nahi ho paya:</b> {{error}}</div>{% endif %}
{% if result %}<div class="result"><b>{{result.heading}}</b><br>{{result.message}}{% if result.separate %}<div class="download-actions"><a class="btn download-btn" href="/download/{{result.label_token}}">Download Label</a><a class="btn download-btn invoice-btn" href="/download/{{result.invoice_token}}">Download Invoice</a></div>{% else %}<br><a href="/download/{{result.token}}" style="display:inline-block;margin-top:8px;color:#067647;font-weight:700">{{result.download_text}}</a>{% endif %}<div class="hint" style="margin-top:10px">Public hosted version: PDF processing server par temporary memory mein hoti hai. Download links 20 minute baad expire ho jate hain. Sirf wahi PDFs upload karein jinke server processing se aap sahmat hain.</div></div>{% endif %}
<div class="tabs"><button class="tab active" onclick="showTab('crop',this)">✂ Label Cropper</button><button class="tab" onclick="showTab('awb',this)">▥ AWB Paste</button></div>
<section id="crop" class="card"><h2 style="margin-top:0">Label Cropper</h2><p class="hint">PDF upload karein. Flipkart mein Label Only ya Label + Invoice ke separate crops choose kar sakte hain.</p><form action="/process/crop" method="post" enctype="multipart/form-data"><div class="grid"><div class="field"><label for="market">Marketplace</label><select id="market" name="marketplace" onchange="updateCropModeOptions()" required><option>Amazon</option><option>Flipkart</option><option>Meesho</option></select></div><div class="field"><label for="mode">Output Format</label><select id="mode" name="mode" required><option value="Label Only (invoice remove)">Label Only — invoice remove</option><option id="original-label-invoice-mode" value="Label + Invoice">Label + Invoice — original pages</option><option id="flipkart-separate-mode" value="Label + Invoice (Separate Crops)" hidden>Label + Invoice — separate cropped PDFs</option></select></div></div><div class="field"><label for="cropfile">Choose PDF</label><input id="cropfile" type="file" name="pdf" accept="application/pdf,.pdf" required></div><div class="notice">SKU + Quantity sirf Amazon label par add honge. Flipkart aur Meesho par add nahi honge.</div><button class="btn" type="submit">Process Label Cropper</button></form></section>
<section id="awb" class="card hidden"><h2 style="margin-top:0">AWB Paste</h2><p class="hint">Original AWB number aur usi ka barcode blank area mein add hoga.</p><form action="/process/awb" method="post" enctype="multipart/form-data"><div class="field"><label for="awbmarket">Marketplace</label><select id="awbmarket" name="marketplace" onchange="awbHint()"><option value="Meesho">Meesho</option><option value="Amazon" disabled>Amazon — disabled</option><option value="Flipkart" disabled>Flipkart — disabled</option></select></div><div class="field"><label for="awbfile">Choose PDF</label><input id="awbfile" type="file" name="pdf" accept="application/pdf,.pdf" required></div><div class="notice">AWB Paste currently sirf Meesho ke liye enabled hai. Amazon aur Flipkart ke labels mein is feature ka use nahi hoga.</div><button class="btn" type="submit">Paste AWB + Barcode</button></form></section><footer>Marketplace Label Manager · Hosted web app · Original PDF overwrite nahi hoti · Temporary results expire after 20 minutes</footer></main><script>function showTab(id,el){document.getElementById('crop').classList.toggle('hidden',id!=='crop');document.getElementById('awb').classList.toggle('hidden',id!=='awb');document.querySelectorAll('.tab').forEach(x=>x.classList.remove('active'));el.classList.add('active')}function awbHint(){}function updateCropModeOptions(){const market=document.getElementById('market').value;const mode=document.getElementById('mode');const separate=document.getElementById('flipkart-separate-mode');const original=document.getElementById('original-label-invoice-mode');const isFlipkart=market==='Flipkart';separate.hidden=!isFlipkart;original.hidden=isFlipkart;if(isFlipkart&&(mode.value==='Label Only (invoice remove)'||mode.value==='Label + Invoice')){mode.value='Label + Invoice (Separate Crops)';}else if(!isFlipkart&&mode.value==='Label + Invoice (Separate Crops)'){mode.value='Label Only (invoice remove)';}}document.addEventListener('DOMContentLoaded',updateCropModeOptions);</script></body></html>'''

RESULTS: dict[str, tuple[bytes, float, str, str]] = {}
RESULT_TTL_SECONDS = 20 * 60
MAX_CACHED_RESULTS = 20

def cleanup_results():
    now = time.time()
    expired = [token for token, item in RESULTS.items() if now - item[1] > RESULT_TTL_SECONDS]
    for token in expired:
        RESULTS.pop(token, None)
    while len(RESULTS) > MAX_CACHED_RESULTS:
        oldest = min(RESULTS, key=lambda token: RESULTS[token][1])
        RESULTS.pop(oldest, None)

def store_result(data: bytes, download_name: str = 'Marketplace_Label_Manager_Output.pdf',
                 mimetype: str = 'application/pdf') -> str:
    import uuid
    cleanup_results()
    token = uuid.uuid4().hex
    RESULTS[token] = (data, time.time(), download_name, mimetype)
    cleanup_results()
    return token

@app.get('/')
def home():
    return render_template_string(HTML, error=None, result=None)

@app.post('/process/crop')
def crop():
    upload = request.files.get('pdf')
    marketplace = request.form.get('marketplace', '')
    mode = request.form.get('mode', OUTPUT_LABEL_ONLY)
    if not upload or not upload.filename.lower().endswith('.pdf'):
        return render_template_string(HTML, error='PDF file select karein.', result=None), 400
    try:
        data, notes = process_label_cropper(upload.read(), marketplace, mode)
        separate_flipkart = marketplace == 'Flipkart' and mode == OUTPUT_LABEL_INVOICE_SEPARATE
        if separate_flipkart:
            label_data, invoice_data = data
            label_token = store_result(label_data, 'Flipkart_Labels_Cropped.pdf')
            invoice_token = store_result(invoice_data, 'Flipkart_Invoices_Cropped.pdf')
            msg = 'Shipping Label aur Tax Invoice alag-alag PDF mein ready hain. Dono ko apne alag button se download karein.'
            result = {
                'separate': True,
                'label_token': label_token,
                'invoice_token': invoice_token,
                'message': msg,
                'heading': 'Both PDFs ready!',
            }
        else:
            token = store_result(data, 'Marketplace_Label_Manager_Output.pdf')
            msg = f'{marketplace}: {len(notes)} output item(s) process hue. '
            if marketplace == 'Amazon': msg += 'SKU aur Quantity label par add kiye gaye.'
            else: msg += 'SKU/Quantity paste nahi kiye gaye.'
            result = {'token':token,'message':msg,
                      'heading':'PDF ready!',
                      'download_text':'Download processed PDF'}
        return render_template_string(HTML, error=None, result=result)
    except ProcessingError as e:
        return render_template_string(HTML, error=str(e), result=None), 400
    except Exception as e:
        return render_template_string(HTML, error=f'Unexpected error: {e}', result=None), 500

@app.post('/process/awb')
def awb():
    upload = request.files.get('pdf')
    marketplace = request.form.get('marketplace', 'Meesho')
    if marketplace != 'Meesho':
        return render_template_string(HTML, error='AWB Paste sirf Meesho ke liye enabled hai.', result=None), 400
    if not upload or not upload.filename.lower().endswith('.pdf'):
        return render_template_string(HTML, error='PDF file select karein.', result=None), 400
    try:
        data, notes = process_awb_paste(upload.read(), 'Meesho')
        token = store_result(data)
        return render_template_string(HTML, error=None, result={'token':token,'message':f'Meesho AWB + barcode paste complete. {len(notes)} page(s) process hue.', 'heading':'PDF ready!', 'download_text':'Download processed PDF'})
    except ProcessingError as e:
        return render_template_string(HTML, error=str(e), result=None), 400
    except Exception as e:
        return render_template_string(HTML, error=f'Unexpected error: {e}', result=None), 500

@app.get('/download/<token>')
def download(token):
    cleanup_results()
    item = RESULTS.get(token)
    if item is None:
        return 'Download link expire ho gaya. PDF dobara process karein.', 404
    data, created, download_name, mimetype = item
    response = send_file(BytesIO(data), mimetype=mimetype, as_attachment=True, download_name=download_name)
    response.headers['Cache-Control'] = 'no-store, max-age=0'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    return response

if __name__ == '__main__':
    port = int(os.environ.get('PORT', os.environ.get('LABEL_MANAGER_PORT', '8765')))
    app.run(host='0.0.0.0', port=port, debug=False, use_reloader=False)
