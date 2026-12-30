import re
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
   page=browser.new_page(viewport={'width':390,'height':844},is_mobile=True,has_touch=True,permissions=['clipboard-read','clipboard-write'])
   # Mock OS share sheet only; ensure the web app hands over real individual files.
   page.add_init_script("""Object.defineProperty(navigator,'canShare',{configurable:true,value:({files}={})=>!!files?.length&&files.every(f=>f instanceof File&&f.size>0)});Object.defineProperty(navigator,'share',{configurable:true,value:async({files})=>{window.__miShared=files.map(f=>({name:f.name,type:f.type,size:f.size}));}});""")
   page.goto('http://127.0.0.1:18766/')
   page.locator('#password').fill('test-private-password');page.locator('#login button').click();page.locator('#uploadBatch').wait_for()
   page.locator('#analyticsTab').click()
   expect(page.locator('#analyticsPane')).to_be_visible()
   expect(page.locator('#analyticsStatus')).to_contain_text('尚无上报')
   result=page.evaluate('''async()=>{const r=await fetch('/api/analytics/ingest',{method:'POST',headers:{'Content-Type':'application/json','X-Mi-Request':'1'},body:JSON.stringify({observed_at:Math.floor(Date.now()/1000),scope:'unknown',source:'test',items:[{note_id:'test123',title:'咪的数据测试',metrics:{likes:4,views:10}}]})});return r.status}''')
   assert result==200
   page.locator('#analyticsRefresh').click()
   expect(page.locator('#analyticsTable')).to_contain_text('咪的数据测试')
   page.locator('#analyticsTable').get_by_role('button',name='详情').click()
   expect(page.locator('dialog')).to_contain_text('历史数据快照')
   page.locator('dialog').evaluate('d=>d.close()')
   page.locator('#materialsTab').click()
   expect(page.locator('#materialsPane')).to_be_visible()
   # All card actions and the always-visible delete button fit without horizontal scroll.
   for width in (320,390):
    page.set_viewport_size({'width':width,'height':844})
    toolbar=page.locator('#materialsPane > .header > .actions');expect(toolbar).to_be_visible();assert toolbar.evaluate('(e)=>e.scrollWidth<=e.clientWidth+1')
    card=page.locator('.card').first;expect(card).to_be_visible()
    tools=card.locator('.tools');assert tools.evaluate('(e)=>e.scrollWidth<=e.clientWidth+1')
    assert card.evaluate("""e=>{const r=e.getBoundingClientRect(),x=e.querySelector('.trash-x').getBoundingClientRect();return x.left>=r.left&&x.right<=r.right&&x.top>=r.top&&x.bottom<=r.bottom&&x.width>=40&&x.height>=40&&r.left>=0&&r.right<=innerWidth&&getComputedStyle(e.querySelector('.trash-x')).position==='absolute'}""")
    assert card.evaluate("""e=>[...e.querySelectorAll('.tools button')].every(b=>{const r=b.getBoundingClientRect(),c=e.getBoundingClientRect();return r.left>=c.left-1&&r.right<=c.right+1})""")
   print('MOBILE TOOLBAR FIT PASS: all card controls and fixed X fit at both 320px and 390px')
   page.locator('#uploadBatch').click()
   png=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jkBcAAAAASUVORK5CYII=')
   page.locator('dialog input[type=file]').set_input_files([{'name':'test-one.png','mimeType':'image/png','buffer':png},{'name':'test-two.png','mimeType':'image/png','buffer':png}])
   page.locator('dialog input[list=categoryChoices]').fill('封面截图测试')
   page.get_by_role('button',name='上传并归类').click();page.locator('dialog').wait_for(state='hidden')
   assert page.locator('.card').count()==2
   # Simulate a slow network: small per-item request must update visible state before confirmation.
   page.evaluate("""()=>{const real=window.fetch.bind(window);window.fetch=(url,opts)=>{if(url==='/api/items/mark'||(url==='/api/items/delete'&&JSON.parse(opts.body).compact)){window.__miQuick={url,body:JSON.parse(opts.body)};return new Promise(resolve=>{window.__miRelease=(fail=false)=>resolve(fail?new Response(JSON.stringify({error:'test failure'}),{status:503}):real(url,opts))})}return real(url,opts)}}""")
   card=page.locator('.card').filter(has_text='test-one');other=page.locator('.card').filter(has_text='test-two')
   other.evaluate('e=>e.dataset.retained="yes"')
   card.get_by_role('button',name='♡ 喜欢',exact=True).click()
   expect(card.get_by_role('button',name='♥ 已喜欢')).to_be_visible()
   assert page.evaluate('window.__miQuick.url')=='/api/items/mark'
   assert set(page.evaluate('window.__miQuick.body'))=={'id','status'}
   expect(other).to_have_attribute('data-retained','yes')
   page.evaluate('window.__miRelease()');expect(page.locator('#toast')).to_contain_text('喜欢')
   expect(card.get_by_role('button',name='♥ 已喜欢')).to_be_enabled()
   card.get_by_role('button',name='☆ 封面').click();expect(card.locator('.cover-tag')).to_be_visible()
   page.evaluate('window.__miRelease(true)');expect(page.locator('#toast')).to_contain_text('已恢复')
   expect(card.locator('.cover-tag')).to_have_count(0)
   card.get_by_role('button',name='移入回收站').click();expect(card).to_have_count(0)
   assert page.evaluate('window.__miQuick.body.compact') is True
   page.evaluate('window.__miRelease()');expect(page.locator('#toast')).to_contain_text('已移入回收站')
   page.locator('#nav button').filter(has_text='回收站').click();expect(card).to_be_visible()
   card.get_by_role('button',name='恢复').click();expect(card).to_have_count(0)
   page.reload();page.locator('#category').select_option('封面截图测试');expect(card.get_by_role('button',name='♥ 已喜欢')).to_be_visible()
   assert page.request.post('http://127.0.0.1:18766/api/items/mark',data={'id':'anything','cover':True},headers={'X-Mi-Request':'1','Origin':'https://other.example'}).status==403
   unauth=browser.new_context();assert unauth.request.post('http://127.0.0.1:18766/api/items/mark',data={'id':'anything','cover':True},headers={'X-Mi-Request':'1','Origin':'http://127.0.0.1:18766'}).status==401;unauth.close()
   print('FAST ACTION PASS: instant marking/delete under delayed network; unchanged card retained; rollback; reload persistence; origin/auth checks')
   # Verify desktop X actually removes the selected card and restores it from the recycle bin.
   desktop=browser.new_page(viewport={'width':1280,'height':900},storage_state=page.context.storage_state())
   desktop.goto('http://127.0.0.1:18766/');card=desktop.locator('.card').filter(has_text='test-one');expect(card).to_be_visible();card.get_by_role('button',name='移入回收站').click();expect(card).to_have_count(0)
   desktop.locator('#nav button').filter(has_text='回收站').click();expect(card).to_be_visible();card.get_by_role('button',name='恢复').click();expect(card).to_have_count(0)
   desktop.locator('#nav button').filter(has_text='全部素材').click();expect(card).to_be_visible();desktop.close()
   print('DESKTOP X PASS: move to recycle bin and restore the original card')
   page.reload();page.locator('#uploadBatch').wait_for();page.locator('#category').select_option('封面截图测试');expect(page.locator('.card')).to_have_count(2)
   page.locator('#selectMode').click();page.locator('#selectAll').click();page.locator('#bulkCover').click();page.locator('#bulk').wait_for(state='hidden');assert page.locator('.cover-tag').count()==2
   page.get_by_role('button',name='可做封面').first.click();assert page.locator('.card').count()==2
   page.reload();page.locator('#uploadBatch').wait_for();page.locator('#category').select_option('封面截图测试');assert page.locator('.card').count()==2 and page.locator('.cover-tag').count()==2
   page.on('dialog',lambda d:d.accept())
   page.locator('.card .image').first.click();page.locator('dialog').get_by_role('button',name='移入回收站').click();page.locator('dialog').wait_for(state='hidden');assert page.locator('.card').count()==1
   page.locator('#selectMode').click();page.locator('#selectAll').click();page.locator('#bulkDelete').click();page.locator('#bulk').wait_for(state='hidden');assert page.locator('.card').count()==0
   page.locator('#nav button').filter(has_text='回收站').click();expect(page.locator('.card')).to_have_count(2)
   page.locator('#selectMode').click();page.locator('#selectAll').click();page.locator('#bulkPurge').click();page.locator('#bulk').wait_for(state='hidden');expect(page.locator('.card')).to_have_count(0)
   page.reload();page.locator('#uploadBatch').wait_for();assert page.locator('.card').count()==6
   print('MOBILE TRASH PASS: detail move, batch move and confirmed permanent purge')
   expect(page.locator('#storageInfo')).to_contain_text('素材库已用',timeout=10000)
   page.locator('#postsTab').click();page.locator('#newPost').click();page.locator('dialog input.field').first.fill('测试成品帖子');page.locator('dialog textarea').fill('测试发布正文');page.locator('dialog input.field').nth(1).fill('小橘猫,封面');page.locator('dialog input[type=file]').set_input_files([{'name':'post-one.png','mimeType':'image/png','buffer':png},{'name':'post-two.png','mimeType':'image/png','buffer':png}]);page.get_by_role('button',name='保存帖子').click();page.locator('.post-card').wait_for();assert page.locator('.post-card').count()==1
   expect(page.locator('.post-gallery img').first).to_have_attribute('src',re.compile(r'\?thumb=1$'))
   assert not page.locator('.post-gallery a').first.get_attribute('href').endswith('?thumb=1')
   page.get_by_role('button',name='保存到相册',exact=True).click()
   for _ in range(100):
    if page.evaluate("() => window.__miShared?.length===2 || [...document.querySelectorAll('button')].some(b=>b.textContent==='图片已就绪，再点保存')"):break
    time.sleep(.1)
   else:raise AssertionError('Photo share did not become ready')
   if not page.evaluate('!!window.__miShared'):page.get_by_role('button',name='图片已就绪，再点保存').click()
   shared=page.evaluate('window.__miShared')
   assert [f['name'] for f in shared]==['01.png','02.png'] and all(f['type']=='image/png' and f['size']==len(png) for f in shared)
   for label,value in [('标题','测试成品帖子'),('正文','测试发布正文'),('标签','#小橘猫 #封面')]:
    page.get_by_role('button',name='复制'+label,exact=True).click()
    expect(page.locator('#toast')).to_contain_text('已复制'+label)
    assert page.evaluate('navigator.clipboard.readText()')==value
   print('ALBUM SHARE PASS: individual files in post order, separated title/body/tags clipboard')
   page.evaluate("Object.defineProperty(navigator,'share',{configurable:true,value:undefined})")
   page.get_by_role('button',name='保存到相册',exact=True).click()
   expect(page.locator('dialog').get_by_role('link',name='下载单张')).to_have_count(2)
   expect(page.locator('dialog').get_by_role('link',name='打开原图 1')).to_be_visible()
   with page.expect_download() as result:page.locator('dialog').get_by_role('link',name='下载 ZIP（备用）').click()
   import zipfile
   with zipfile.ZipFile(result.value.path()) as z:assert z.namelist()==['01.png','02.png','caption.txt']
   page.reload();page.locator('.post-card').wait_for();assert page.locator('.post-card').count()==1
   page.get_by_role('button',name='查看详情').click();page.get_by_role('button',name='删除成品').click();page.locator('.post-card').wait_for(state='detached')
   print('MOBILE UI PASS: batch screenshot, delete, storage, grouped post upload, individual image share, fallback ZIP, separated clipboard and persistence')
   # Review table: mobile layout, bulk paste, edit, decisions, submit, refresh.
   page.locator('#draftsTab').click();page.locator('#newDraft').click()
   page.locator('#draftTitle').fill('一些得意的小猫')
   page.get_by_role('button',name='编辑标题与正文候选').click()
   page.get_by_role('textbox',name='标题候选').fill('备选标题A\n备选标题B')
   page.get_by_role('textbox',name='正文候选').fill('正文A\n正文B')
   page.get_by_role('button',name='应用候选').click()
   page.get_by_role('button',name='备选标题B',exact=True).click()
   expect(page.locator('#draftTitle')).to_have_value('备选标题B')
   page.get_by_role('button',name='正文B',exact=True).click()
   expect(page.get_by_role('textbox',name='正文',exact=True)).to_have_value('正文B')
   page.locator('#draftTitle').fill('一些得意的小猫')
   page.get_by_role('textbox',name='正文',exact=True).fill('自定义正文')
   page.get_by_role('button',name='批量粘贴').click()
   page.locator('dialog textarea').fill('第一条\n第二条\n第三条')
   page.get_by_role('button',name='加入审核表').click()
   rows=page.locator('#draftRows .review-row');expect(rows).to_have_count(3)
   for width in (320,390):
    page.set_viewport_size({'width':width,'height':844})
    assert page.locator('#draftEditor').evaluate('e=>e.scrollWidth<=e.clientWidth+1')
   rows.first.locator('.review-original input[type=file]').set_input_files({'name':'review.png','mimeType':'image/png','buffer':png})
   expect(rows.first.locator('.review-original img')).to_be_visible()
   rows.first.locator('.reference-preview').click()
   expect(page.locator('dialog .review-zoom')).to_be_visible()
   page.locator('dialog').get_by_role('button',name='关闭').click()
   rows.first.get_by_label('候选文案').fill('修改后第一条')
   expect(page.locator('#draftCounts')).to_have_text('保留 3 · 丢弃 0')
   expect(rows.first.get_by_text('✓ 保留')).to_be_visible()
   rows.nth(1).get_by_role('button',name='素材库选图').click()
   page.locator('dialog input.field').fill('')
   page.locator('.review-library button').first.click()
   expect(rows.nth(1).locator('.review-original img')).to_be_visible()
   rows.nth(1).get_by_role('button',name='设为首图',exact=True).click()
   expect(rows.nth(1).get_by_role('button',name='已选首图')).to_have_attribute('aria-pressed','true')
   rows.nth(2).get_by_role('button',name='丢弃',exact=True).click()
   expect(rows.nth(2).get_by_role('button',name='设为首图')).to_be_disabled()
   rows.nth(2).get_by_role('button',name='恢复采用').click()
   expect(page.locator('#draftCounts')).to_have_text('保留 3 · 丢弃 0')
   rows.nth(2).get_by_role('button',name='丢弃',exact=True).click()
   expect(page.locator('#draftCounts')).to_have_text('保留 2 · 丢弃 1')
   page.get_by_role('textbox',name='审批意见').fill('首图夸张，保持炸毛感')
   page.get_by_role('button',name='保存草稿').click();expect(page.locator('#toast')).to_contain_text('草稿已保存')
   page.reload();expect(page.locator('#draftTitle')).to_have_value('一些得意的小猫')
   expect(page.get_by_role('button',name='备选标题B',exact=True)).to_be_visible()
   expect(page.get_by_role('textbox',name='正文',exact=True)).to_have_value('自定义正文')
   expect(rows.first.get_by_label('候选文案')).to_have_value('修改后第一条')
   expect(rows.nth(1).get_by_role('button',name='已选首图')).to_have_attribute('aria-pressed','true')
   expect(page.get_by_role('textbox',name='审批意见')).to_have_value('首图夸张，保持炸毛感')
   expect(rows.first.locator('.review-original img')).to_be_visible()
   page.get_by_role('button',name='提交最终稿').click()
   expect(page.locator('#draftEditor')).to_contain_text('待审批稿件会出现在这里')
   expect(page.locator('#pendingReviews')).to_have_attribute('aria-selected','true')
   page.locator('#approvedReviews').click()
   expect(page.locator('#draftState')).to_contain_text('最终稿已提交')
   expect(page.locator('#approvedReviews span')).to_have_text('1')
   expect(page.locator('#pendingReviews span')).to_have_text('0')
   expect(page.locator('.review-final-row')).to_have_count(2)
   expect(page.locator('.review-final-row').first).to_contain_text('第二条')
   expect(page.locator('.review-final-row').first).to_contain_text('首图')
   page.reload();expect(page.locator('#draftState')).to_contain_text('最终稿已提交')
   page.locator('#pendingReviews').click();expect(page.locator('#draftEditor')).to_contain_text('待审批稿件会出现在这里')
   page.locator('#approvedReviews').click();expect(page.locator('#draftState')).to_contain_text('最终稿已提交')
   page.get_by_role('button',name='重新编辑').click()
   expect(page.locator('#draftTitle')).to_have_value('一些得意的小猫')
   page.get_by_role('button',name='保存为待审批').click()
   expect(page.locator('#pendingReviews span')).to_have_text('1')
   expect(page.locator('#approvedReviews span')).to_have_text('0')
   page.get_by_role('button',name='提交最终稿').click()
   expect(page.locator('#approvedReviews span')).to_have_text('1')
   page.locator('#materialsTab').click();expect(page.locator('#uploadBatch')).to_be_visible()
   page.locator('#nav button').filter(has_text='已采用').click()
   expect(page.locator('.card')).to_have_count(1)
   expect(page.locator('.card .status')).to_have_text('已采用')
   page.locator('#nav button').filter(has_text='已入库').click()
   expect(page.locator('.card')).to_have_count(5)
   print('REVIEW UI PASS: compact mobile table, paste, edited text, decisions, submit, persistence, materials navigation')
   # Loading a separate tab must only request review thumbnails, not full original images.
   fast=browser.new_page(viewport={'width':390,'height':844},storage_state=page.context.storage_state())
   requests=[]
   fast.on('request',lambda request:requests.append(request.url))
   fast.goto('http://127.0.0.1:18766/#drafts-approved')
   expect(fast.locator('#draftState')).to_contain_text('最终稿已提交')
   expect(fast.locator('.review-original img')).to_have_count(2)
   expected=fast.locator('.review-original img').evaluate_all('xs=>xs.map(x=>x.getAttribute("src"))')
   assert not any('/api/items' in u or '/api/catalog' in u for u in requests)
   assert all(path.endswith('?thumb=1') for path in expected)
   assert all(any(u.endswith(path) for path in expected) for u in requests if '/api/images/' in u)
   fast.locator('#materialsTab').click()
   expect(fast.locator('.card')).to_have_count(6)
   assert any('/api/items?compact=1' in u for u in requests)
   # Seed a larger isolated catalog to check progressive rendering and full-filter selection.
   original=fast.evaluate("async()=>{const r=await fetch('/api/items');if(!r.ok)throw Error('catalog '+r.status);return r.json()}")
   extra=[{'id':'perf-'+str(i),'text':'performance sample '+str(i),'category':'性能验证','status':'pending','created':i} for i in range(51)]
   assert fast.evaluate("async rows=>(await fetch('/api/items',{method:'PUT',headers:{'Content-Type':'application/json','X-Mi-Request':'1'},body:JSON.stringify(rows)})).status",original+extra)==200
   fast.reload();expect(fast.locator('.card')).to_have_count(24)
   fast.locator('#loadMoreMaterials').click();expect(fast.locator('.card')).to_have_count(48)
   fast.locator('#category').select_option('性能验证');expect(fast.locator('.card')).to_have_count(24)
   fast.locator('#selectMode').click();fast.locator('#selectAll').click();expect(fast.locator('#selectedCount')).to_contain_text('51')
   # Reference upload compresses a large screenshot; finished-post path stays untouched.
   fast.locator('#selectMode').click()
   big=fast.evaluate("""async()=>{const canvas=document.createElement('canvas');canvas.width=2400;canvas.height=1800;const ctx=canvas.getContext('2d');for(let y=0;y<1800;y+=8){for(let x=0;x<2400;x+=8){ctx.fillStyle='rgb('+((x*y)%256)+','+((x+y*7)%256)+','+((y+x*3)%256)+')';ctx.fillRect(x,y,8,8)}}return canvas.toDataURL('image/png').split(',')[1]}""")
   fast.locator('#uploadBatch').click()
   fast.locator('dialog input[type=file]').set_input_files({'name':'big-reference.png','mimeType':'image/png','buffer':base64.b64decode(big)})
   fast.locator('dialog input[list=categoryChoices]').fill('压缩验证')
   fast.get_by_role('button',name='上传并归类').click();fast.locator('dialog').wait_for(state='hidden')
   img=fast.locator('.card img').first
   expect(img).to_be_visible()
   result=img.evaluate("""async e=>{await e.decode();const r=await fetch(e.src);return {width:e.naturalWidth,height:e.naturalHeight,size:(await r.blob()).size}}""")
   assert max(result['width'],result['height'])<=1200 and result['size']<=240*1024
   print('REFERENCE COMPRESSION PASS:',result)
   # Exercise the actual list on mobile, including transient thumbnail failures.
   from io import BytesIO
   from PIL import Image
   def sample(n):
    buf=BytesIO()
    Image.new('RGB',(64,64),(n,40,50)).save(buf,'PNG')
    return dict(id=f'scroll-{n}',text=f'滚动校验{n}',category='滚动校验',status='pending',created=n,image='data:image/png;base64,'+base64.b64encode(buf.getvalue()).decode())
   samples=[sample(n) for n in range(62)]
   assert fast.evaluate("async rows=>(await fetch('/api/items',{method:'PUT',headers:{'Content-Type':'application/json','X-Mi-Request':'1'},body:JSON.stringify(rows)})).status",original+samples)==200
   failed=set()
   def flaky(route):
    url=route.request.url
    if url not in failed and len(failed)<4:
     failed.add(url);route.fulfill(status=503,body='temporarily unavailable')
    else:route.continue_()
   fast.route('**/api/legacy-image/**/scroll-*',flaky)
   fast.reload()
   fast.locator('#q').fill('滚动校验')
   expect(fast.locator('#grid article')).to_have_count(24)
   for _ in range(2):fast.locator('#loadMoreMaterials').click()
   expect(fast.locator('#grid article')).to_have_count(62)
   fast.evaluate("""async()=>{const cards=[...document.querySelectorAll('#grid article')];for(const list of [cards,[...cards].reverse(),cards])for(let i=0;i<list.length;i+=3){list[i].scrollIntoView();await new Promise(requestAnimationFrame)}}""")
   fast.evaluate("""async()=>{const cards=[...document.querySelectorAll('#grid article')];for(let i=0;i<cards.length;i+=3){cards[i].scrollIntoView();await new Promise(r=>setTimeout(r,80))}}""")
   fast.wait_for_function("()=>[...document.querySelectorAll('#grid article img')].filter(i=>i.complete&&i.naturalWidth).length===62",timeout=20000)
   assert len(failed)==4
   print('RAPID SCROLL PASS: 62 decoded previews with 4 initial failures')
   fast.close()
   print('PERFORMANCE UI PASS: no catalog requests on drafts, compact catalog, 24-card pages and full-filter select')
   page.locator('#draftsTab').click()
   page.locator('#pendingReviews').click()
   for label in ['队列甲','队列乙']:
    page.locator('#newDraft').click()
    page.locator('#draftTitle').fill(label)
    page.locator('#draftRows').get_by_label('候选文案').first.fill(label)
    page.get_by_role('button',name='保存草稿').click()
    expect(page.locator('#draftList')).to_contain_text(label)
   page.locator('#draftTitle').fill('队列乙修改')
   page.locator('#draftList button').filter(has_text='队列甲').click()
   expect(page.locator('#draftTitle')).to_have_value('队列甲')
   expect(page.locator('#draftList')).to_contain_text('队列乙修改')
   dialogs=[]
   page.on('dialog',lambda d:dialogs.append(d.message))
   page.get_by_role('button',name='提交最终稿').click()
   expect(page.locator('#draftTitle')).to_have_value('队列乙修改')
   expect(page.locator('#pendingReviews')).to_have_attribute('aria-selected','true')
   assert not dialogs
   browser.close()
 finally:p.terminate();p.wait()


