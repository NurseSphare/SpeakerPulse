import os
from playwright.sync_api import sync_playwright
URL=os.getenv('TEST_URL','http://127.0.0.1:8765')
with sync_playwright() as p:
 b=p.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH','/usr/bin/chromium'),args=['--no-sandbox'],headless=True)
 admin=b.new_context(viewport={'width':1440,'height':900});page=admin.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
 page.goto(URL+'/admin');page.locator('#pw').fill(os.environ['TEST_PASSWORD']);page.locator('#login button[type=submit]').click();page.wait_for_url('**/admin');page.locator('[name=title]').fill('Browser integration test');page.locator('#newsession button').click();page.wait_for_url('**/admin/sessions/*');sid=page.url.split('/')[-1];code=page.locator('.code').inner_text();assert code
 audience=b.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True);ap=audience.new_page();ap.on('pageerror',lambda e:errors.append(str(e)));ap.goto(URL+'/join/'+code);ap.locator('[data-kind=reaction]').first.click();ap.locator('#comment textarea').fill('Wonderful presentation');ap.locator('#comment button').click();ap.locator('#comment textarea').wait_for();
 for n in range(4):
  ap.locator('#question textarea').fill('Question '+str(n+1));ap.locator('#question button').click();ap.wait_for_function("document.querySelector('#question textarea').value === ''")
 sp=admin.new_page();sp.on('pageerror',lambda e:errors.append(str(e)));sp.goto(URL+'/speaker/'+sid);sp.locator('.q-live').nth(2).wait_for();assert sp.locator('.q-live').count()==3;sp.locator('.bubble').first.wait_for();sp.locator('.q-live button').first.click();sp.get_by_text('Question 4',exact=True).wait_for();ap.get_by_text('✓ Answered',exact=True).wait_for();sp.wait_for_timeout(500);assert sp.locator('.q-live').count()==3;assert not errors,errors
 sp.screenshot(path='/tmp/speakerpulse-browser.png');ap.screenshot(path='/tmp/speakerpulse-audience.png');print('PASS: Chromium admin sign-in, session creation, mobile-sized audience page, comment, reaction, four questions, speaker rendering, answer transition and audience status.');b.close()
