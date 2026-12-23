from pathlib import Path
import time,tempfile,subprocess,os,sys,base64,urllib.request,shutil
from playwright.sync_api import sync_playwright
root=Path(__file__).parent
with tempfile.TemporaryDirectory() as d:
 p=subprocess.Popen([sys.executable,str(root/'server.py')],env=dict(os.environ,MI_DB=d+'/db.sqlite',MI_PASSWORD='test-private-password',PORT='18766',MI_ORIGIN='http://127.0.0.1:18766'),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
 try:
  for _ in range(50):
   try:
    urllib.request.urlopen('http://127.0.0.1:18766/healthz');break
   except Exception:time.sleep(.1)
  with sync_playwright() as pw:
   browser=pw.chromium.launch(executable_path=shutil.which('google-chrome') or shutil.which('chromium'),args=['--no-sandbox'])
   page=browser.new_page(viewport={'width':390,'height':844},is_mobile=True,has_touch=True)
   page.goto('http://127.0.0.1:18766/')
   page.locator('#password').fill('test-private-password');page.locator('#login button').click();page.locator('#uploadBatch').wait_for()
   page.locator('#uploadBatch').click()
   png=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jkBcAAAAASUVORK5CYII=')
   page.locator('dialog input[type=file]').set_input_files([{'name':'test-one.png','mimeType':'image/png','buffer':png},{'name':'test-two.png','mimeType':'image/png','buffer':png}])
   page.locator('dialog input[list=categoryChoices]').fill('封面截图测试')
   page.get_by_role('button',name='上传并归类').click();page.locator('dialog').wait_for(state='hidden')
   assert page.locator('.card').count()==2
   page.locator('#selectMode').click();page.locator('#selectAll').click();page.locator('#bulkCover').click();page.locator('#bulk').wait_for(state='hidden');assert page.locator('.cover-tag').count()==2
   page.get_by_role('button',name='可做封面').first.click();assert page.locator('.card').count()==2
   page.reload();page.locator('#uploadBatch').wait_for();page.locator('#category').select_option('封面截图测试');assert page.locator('.card').count()==2 and page.locator('.cover-tag').count()==2
   print('MOBILE UI PASS: login, multi-file selection, custom category, multi-select cover flag, reload persisted')
   browser.close()
 finally:p.terminate();p.wait()
