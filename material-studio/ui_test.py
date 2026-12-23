from pathlib import Path
import time,tempfile,subprocess,os,sys,base64,urllib.request,shutil
from playwright.sync_api import sync_playwright, expect
root=Path(__file__).parent
with tempfile.TemporaryDirectory() as d:
 p=subprocess.Popen([sys.executable,str(root/'server.py')],env=dict(os.environ,MI_MIN_DISK_FREE='0',MI_DB=d+'/db.sqlite',MI_PASSWORD='test-private-password',PORT='18766',MI_ORIGIN='http://127.0.0.1:18766'),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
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
   page.on('dialog',lambda d:d.accept())
   page.locator('.card .image').first.click();page.get_by_role('button',name='删除素材').click();page.locator('dialog').wait_for(state='hidden');assert page.locator('.card').count()==1
   page.locator('#selectMode').click();page.locator('#selectAll').click();page.locator('#bulkDelete').click();page.locator('#bulk').wait_for(state='hidden');assert page.locator('.card').count()==0
   page.reload();page.locator('#uploadBatch').wait_for();assert page.locator('.card').count()==6
   expect(page.locator('#storageInfo')).to_contain_text('素材库已用',timeout=10000)
   print('MOBILE UI PASS: login, multi-file selection, custom category, cover flag, single/batch delete and storage metrics')
   browser.close()
 finally:p.terminate();p.wait()
