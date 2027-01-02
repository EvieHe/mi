"""Browser acceptance using a real silent test MP4; no actual Jimeng generation."""
import base64, os, shutil, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
ROOT=Path(__file__).parent
VIDEO=base64.b64decode("AAAAIGZ0eXBpc29tAAACAGlzb21pc28yYXZjMW1wNDEAAAOxbW9vdgAAAGxtdmhkAAAAAAAAAAAAAAAAAAAD6AAAA+gAAQAAAQAAAAAAAAAAAAAAAAEAAAAAAAAAAAAAAAAAAAABAAAAAAAAAAAAAAAAAABAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAgAAAtx0cmFrAAAAXHRraGQAAAADAAAAAAAAAAAAAAABAAAAAAAAA+gAAAAAAAAAAAAAAAAAAAAAAAEAAAAAAAAAAAAAAAAAAAABAAAAAAAAAAAAAAAAAABAAAAAAEAAAABgAAAAAAAkZWR0cwAAABxlbHN0AAAAAAAAAAEAAAPoAAAIAAABAAAAAAJUbWRpYQAAACBtZGhkAAAAAAAAAAAAAAAAAAAoAAAAKABVxAAAAAAALWhkbHIAAAAAAAAAAHZpZGUAAAAAAAAAAAAAAABWaWRlb0hhbmRsZXIAAAAB/21pbmYAAAAUdm1oZAAAAAEAAAAAAAAAAAAAACRkaW5mAAAAHGRyZWYAAAAAAAAAAQAAAAx1cmwgAAAAAQAAAb9zdGJsAAAAv3N0c2QAAAAAAAAAAQAAAK9hdmMxAAAAAAAAAAEAAAAAAAAAAAAAAAAAAAAAAEAAYABIAAAASAAAAAAAAAABFUxhdmM2MS4xOS4xMDEgbGlieDI2NAAAAAAAAAAAAAAAGP//AAAANWF2Y0MBZAAK/+EAGGdkAAqs2UQ2wEQAAAMABAAAAwBQPEiWWAEABmjr48siwP34+AAAAAAQcGFzcAAAAAEAAAABAAAAFGJ0cnQAAAAAAAAbKAAAAAAAAAAYc3R0cwAAAAAAAAABAAAACgAABAAAAAAUc3RzcwAAAAAAAAABAAAAAQAAAGBjdHRzAAAAAAAAAAoAAAABAAAIAAAAAAEAABQAAAAAAQAACAAAAAABAAAAAAAAAAEAAAQAAAAAAQAAFAAAAAABAAAIAAAAAAEAAAAAAAAAAQAABAAAAAABAAAIAAAAABxzdHNjAAAAAAAAAAEAAAABAAAACgAAAAEAAAA8c3RzegAAAAAAAAAAAAAACgAAAuIAAAAPAAAADAAAAAwAAAAMAAAAFQAAAA4AAAAMAAAADAAAABUAAAAUc3RjbwAAAAAAAAABAAAD4QAAAGF1ZHRhAAAAWW1ldGEAAAAAAAAAIWhkbHIAAAAAAAAAAG1kaXJhcHBsAAAAAAAAAAAAAAAALGlsc3QAAAAkqXRvbwAAABxkYXRhAAAAAQAAAABMYXZmNjEuNy4xMDMAAAAIZnJlZQAAA21tZGF0AAACrgYF//+q3EXpvebZSLeWLNgg2SPu73gyNjQgLSBjb3JlIDE2NCByMzEwOCAzMWUxOWY5IC0gSC4yNjQvTVBFRy00IEFWQyBjb2RlYyAtIENvcHlsZWZ0IDIwMDMtMjAyMyAtIGh0dHA6Ly93d3cudmlkZW9sYW4ub3JnL3gyNjQuaHRtbCAtIG9wdGlvbnM6IGNhYmFjPTEgcmVmPTMgZGVibG9jaz0xOjA6MCBhbmFseXNlPTB4MzoweDExMyBtZT1oZXggc3VibWU9NyBwc3k9MSBwc3lfcmQ9MS4wMDowLjAwIG1peGVkX3JlZj0xIG1lX3JhbmdlPTE2IGNocm9tYV9tZT0xIHRyZWxsaXM9MSA4eDhkY3Q9MSBjcW09MCBkZWFkem9uZT0yMSwxMSBmYXN0X3Bza2lwPTEgY2hyb21hX3FwX29mZnNldD0tMiB0aHJlYWRzPTMgbG9va2FoZWFkX3RocmVhZHM9MSBzbGljZWRfdGhyZWFkcz0wIG5yPTAgZGVjaW1hdGU9MSBpbnRlcmxhY2VkPTAgYmx1cmF5X2NvbXBhdD0wIGNvbnN0cmFpbmVkX2ludHJhPTAgYmZyYW1lcz0zIGJfcHlyYW1pZD0yIGJfYWRhcHQ9MSBiX2JpYXM9MCBkaXJlY3Q9MSB3ZWlnaHRiPTEgb3Blbl9nb3A9MCB3ZWlnaHRwPTIga2V5aW50PTI1MCBrZXlpbnRfbWluPTEwIHNjZW5lY3V0PTQwIGludHJhX3JlZnJlc2g9MCByY19sb29rYWhlYWQ9NDAgcmM9Y3JmIG1idHJlZT0xIGNyZj0yMy4wIHFjb21wPTAuNjAgcXBtaW49MCBxcG1heD02OSBxcHN0ZXA9NCBpcF9yYXRpbz0xLjQwIGFxPTE6MS4wMACAAAAALGWIhAAR//7n4/wKabWrE4uNUAq6ptdyoujXHtijNqS8fduEPbEXDp99ZCmBAAAAC0GaJGxBD/6qVR5QAAAACEGeQniHfwI3AAAACAGeYXRDfwLuAAAACAGeY2pDfwLvAAAAEUGaaEmoQWiZTAh3//6pllpBAAAACkGehkURLDv/AjcAAAAIAZ6ldEN/Au8AAAAIAZ6nakN/Au4AAAARQZqpSahBbJlMCG///qeEqYA=")
URL='http://127.0.0.1:18769'
with tempfile.TemporaryDirectory() as d:
 p=subprocess.Popen([sys.executable,str(ROOT/'server.py')],env=dict(os.environ,MI_MIN_DISK_FREE='0',MI_DB=d+'/db.sqlite',MI_PASSWORD='test-private-password',PORT='18769',MI_ORIGIN=URL),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
 try:
  for _ in range(60):
   try:urllib.request.urlopen(URL+'/healthz');break
   except OSError:time.sleep(.1)
  with sync_playwright() as pw:
   browser=pw.chromium.launch(executable_path=shutil.which('google-chrome') or shutil.which('chromium'),args=['--no-sandbox'])
   page=browser.new_page(viewport={'width':390,'height':844},is_mobile=True,has_touch=True,accept_downloads=True)
   page.goto(URL);page.locator('#password').fill('test-private-password');page.locator('#login button').click()
   page.locator('#videoTab').click();expect(page.locator('#videosPane')).to_be_visible();expect(page.locator('#materialsPane')).to_be_hidden()
   expect(page.locator('#videoPrompt')).to_be_hidden();expect(page.locator('#videoPrompt')).to_have_value('')
   page.locator('#videoTitle').fill('视频回归验收')
   page.locator('#videoSource').set_input_files({'name':'sample.mp4','mimeType':'video/mp4','buffer':VIDEO})
   page.locator('#videoSubmit').click()
   card=page.locator('.video-card').filter(has_text='视频回归验收');expect(card).to_contain_text('等待生成')
   page.reload();expect(page.locator('#videosPane')).to_be_visible();expect(card).to_contain_text('等待生成')
   card.locator('.video-worker summary').first.click();card.get_by_role('button',name='领取唯一生成任务').click();expect(card).to_contain_text('提交确认中')
   card.locator('.video-worker summary').first.click();card.get_by_placeholder('真实即梦回执 / 已确认存在的唯一任务标记').fill('offline-fixture')
   card.get_by_role('button',name='确认即梦已提交').click();expect(card).to_contain_text('正在生成')
   # Real same-origin browser fetch shares the test login cookie across Playwright versions.
   j=page.evaluate("async()=>{const r=await fetch('/api/videos');if(!r.ok)throw Error('video list '+r.status);return (await r.json()).items[0]}");assert j['creativeNotes']=='' and j['promptOrigin']=='none'
   trace=page.evaluate("""async j=>{const r=await fetch('/api/videos/'+j.id+'/transition',{method:'POST',headers:{'Content-Type':'application/json','X-Mi-Request':'1'},body:JSON.stringify({revision:j.revision,action:'progress',message:'原创策划执行中',creativePlan:'标题候选：咪的祝福；字幕方案：按真实对白',actualPrompt:'实际使用的原创提示词',promptProviderRef:j.providerRef})});return {status:r.status,body:await r.text()}}""",j);assert trace['status']==200,trace
   page.reload();expect(card).to_contain_text('原创策划执行中')
   card.locator('.video-worker summary').first.click()
   card.locator('.video-worker input[type=file]').set_input_files({'name':'result.mp4','mimeType':'video/mp4','buffer':VIDEO})
   card.get_by_role('button',name='上传带原声 MP4 成品').click();expect(card).to_contain_text('第1版成品')
   card.locator('.video-worker summary').first.click()
   card.get_by_placeholder('验收记录：首中尾、角色、卡点、音画和具体不足').fill('测试片，仅验证上传和下载')
   card.get_by_role('button',name='验收通过，通知用户').click();expect(card).to_contain_text('待你验收')
   with page.expect_download() as download:card.get_by_role('link',name='下载 MP4').click()
   assert Path(download.value.path()).read_bytes()==VIDEO
   # Preview and original download are distinct authenticated endpoints.
   preview=card.locator('.video-result').first
   preview.get_by_role('button',name='预览成品').click()
   media=preview.locator('video');expect(media).to_be_visible(timeout=30000)
   assert '/preview/result-1' in media.get_attribute('src')
   expect(preview.locator('.video-preview-open')).to_be_visible()
   assert media.evaluate("(v)=>v.playsInline && v.controls")
   # Poll the real element instead of wait_for_function string eval (blocked by the production CSP on Playwright 1.51).\n   for _ in range(75):\n    if media.evaluate("(v)=>v.readyState>=1"):break\n    time.sleep(.2)\n   assert media.evaluate("(v)=>v.readyState>=1"),"preview did not load metadata"
   data=page.evaluate("""async id=>{let url='/api/videos/'+id+'/preview/result-1';let st=await fetch(url+'?status=1');let range=await fetch(url,{headers:{Range:'bytes=0-31'}});return {status:st.status,details:await st.json(),range:range.status,length:(await range.arrayBuffer()).byteLength,headers:range.headers.get('Content-Range')}}""",j['id'])
   assert data['status']==200 and data['details']['state']=='ready' and data['range']==206 and data['length']==32 and data['headers'].startswith('bytes 0-31/'),data
   assert browser.new_context().request.get(URL+'/api/videos/'+j['id']+'/preview/result-1?status=1').status==401
   preview.get_by_role('button',name='收起预览').click();expect(media).to_have_count(0)
   card.get_by_role('button',name='满意，完成').click();expect(card).to_contain_text('已验收')
   card.get_by_text('完整生成复盘 / 状态记录',exact=True).click()
   card.get_by_text('实际创作方案',exact=True).click();expect(card.get_by_text('标题候选：咪的祝福；字幕方案：按真实对白',exact=True)).to_be_visible()
   card.get_by_text('实际提交提示词 · offline-fixture',exact=True).click();expect(card.get_by_text('实际使用的原创提示词',exact=True)).to_be_visible()
   # Direct owner UI replacement uses an explicit file selection and a confirmation dialog.
   replacement=VIDEO+b'\x00\x00\x00\x08free'
   card.locator('.video-replace summary').click()
   card.locator('.video-replace input[type=file]').set_input_files({'name':'revised.mp4','mimeType':'video/mp4','buffer':replacement})
   page.once('dialog',lambda dialog:dialog.accept())
   card.get_by_role('button',name='替换当前成片').click()
   expect(card).to_contain_text('当前成片 · 第2版成品')
   page.reload();expect(card).to_contain_text('已验收');expect(card).to_contain_text('当前成片 · 第2版成品')
   latest=card.locator('.video-result').filter(has_text='当前成片');expect(latest).to_be_visible()
   older=card.locator('details').filter(has_text='历史成品（1版）');expect(older.locator('.video-result')).to_be_hidden()
   with page.expect_download() as download:latest.get_by_role('link',name='下载 MP4').click()
   assert Path(download.value.path()).read_bytes()==replacement
   older.locator('summary').click();expect(older.locator('.video-result')).to_be_visible()
   with page.expect_download() as download:older.get_by_role('link',name='下载 MP4').click()
   assert Path(download.value.path()).read_bytes()==VIDEO
   latest.get_by_role('button',name='预览成品').click()
   expect(latest.locator('video')).to_be_visible(timeout=30000)
   assert '/preview/result-2' in latest.locator('video').get_attribute('src')
   latest.get_by_role('button',name='收起预览').click()
   older.get_by_role('button',name='预览成品').click()
   expect(older.locator('video')).to_be_visible(timeout=30000)
   assert '/preview/result-1' in older.locator('video').get_attribute('src')
   older.get_by_role('button',name='收起预览').click()
   for width in (320,390,1280):
    page.set_viewport_size({'width':width,'height':844});assert page.locator('#videosPane').evaluate('(e)=>e.scrollWidth<=e.clientWidth+1')
   page.locator('#postsTab').click();expect(page.locator('#postsPane')).to_be_visible();expect(page.locator('#videosPane')).to_be_hidden()
   browser.close()
   print('VIDEO UI PASS: upload, queue, refresh, claim, receipt, result upload, exact download, acceptance, optional note hidden, persistent creative plan and actual prompt, owner replacement confirmation, current and historical exact downloads, authenticated lightweight preview and Range, mobile/desktop, existing tabs')
 finally:p.terminate();p.wait()
