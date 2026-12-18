/* Real Chromium against the isolated Flask fixture server. No live Gemini calls. */
const {chromium} = require(process.env.ASTRA_PLAYWRIGHT_PATH || 'playwright');
const fs = require('fs');
const path = require('path');
const assert = require('assert/strict');

(async () => {
  const browser = await chromium.launch({channel:'msedge',headless:true});
  const context = await browser.newContext({viewport:{width:1440,height:1000}});
  const page = await context.newPage();
  const errors=[], overflows=[], checks=[];
  page.on('pageerror', e=>errors.push(e.message));
  page.on('console', msg=>{if(msg.type()==='error')errors.push(msg.text())});
  const base='http://127.0.0.1:5051';
  const out=path.resolve('tests/browser-artifacts'); fs.mkdirSync(out,{recursive:true});
  const email=`browser-${Date.now()}@example.test`;
  const password='Browser-verification-passphrase';
  await page.goto(base+'/register');
  await page.getByLabel('Full name',{exact:true}).fill('Jordan Lee');
  await page.getByLabel('Email address',{exact:true}).fill(email);
  await page.getByLabel('Password',{exact:true}).fill(password);
  await page.locator('button[type=submit]').click();
  await page.waitForURL('**/dashboard');
  checks.push('Registration and empty dashboard');
  await page.goto(base+'/analyze');
  await page.locator('#resume').setInputFiles(path.resolve('tests/browser-artifacts/resume.pdf'));
  await page.locator('#jobTitle').fill('Python Backend Developer');
  await page.locator('#company').fill('Northstar Labs');
  await page.locator('#job_description').fill('Build Python backend services and REST APIs with Flask. SQL database integration is required. Docker is preferred.');
  await page.locator('[name=candidate_name]').fill('Jordan Lee');
  await page.locator('#analyzeButton').click();
  await page.waitForURL(/\/analysis\/[a-f0-9]{32}$/);
  const report=new URL(page.url()).pathname;
  checks.push('File picker, upload, analysis and report navigation');
  await page.goto(base+report+'/requirements');
  await page.locator('#requirementFilter').selectOption('Partially Demonstrated');
  assert.equal(await page.locator('.requirement-card:visible').count(),1);
  await page.locator('.requirement-card:visible summary').click();
  checks.push('Requirement filter and expandable evidence');
  await page.goto(base+report);
  const downloadPromise=page.waitForEvent('download');
  await page.getByRole('link',{name:'Download PDF'}).click();
  const download=await downloadPromise;
  await download.saveAs(path.join(out,'report.pdf'));
  assert(fs.readFileSync(path.join(out,'report.pdf')).subarray(0,5).toString()==='%PDF-');
  checks.push('PDF download');
  const routes=['/','/dashboard','/history','/profile','/analyze',report,report+'/requirements',report+'/projects',report+'/resume-quality',report+'/action-plan','/compare'];
  for (const width of [1920,1440,1024,768,430,390,375]) {
    await page.setViewportSize({width,height:1000});
    for (const route of routes) {
      const response=await page.goto(base+route);
      assert.equal(response.status(),200,route);
      await page.waitForTimeout(100);
      const result=await page.evaluate(()=>{
        const width=document.documentElement.clientWidth;
        return {width,scroll:document.documentElement.scrollWidth,culprits:[...document.querySelectorAll('body *')].filter(e=>e.getBoundingClientRect().right>width+2 && getComputedStyle(e).position!=='fixed' && !e.closest('.table-scroll,.comparison-metrics')).slice(0,8).map(e=>e.tagName+'.'+e.className)};
      });
      if(result.scroll>result.width+2) overflows.push({viewport:width,route,...result});
    }
    if(width===1440 || width===390) {
      for (const [name,route] of [['dashboard','/dashboard'],['report',report],['upload','/analyze']]) {
        await page.goto(base+route); await page.waitForTimeout(900);
        await page.screenshot({path:path.join(out,`${name}-${width}.png`),fullPage:true});
      }
    }
  }
  checks.push('77 route/viewport combinations');
  await page.setViewportSize({width:390,height:844});
  await page.goto(base+'/dashboard');
  await page.getByRole('button',{name:'Menu',exact:true}).click();
  assert.equal(await page.locator('.mobile-menu').getAttribute('aria-expanded'),'true');
  await page.keyboard.press('Escape');
  assert.equal(await page.locator('.mobile-menu').getAttribute('aria-expanded'),'false');
  checks.push('Mobile menu keyboard interaction');
  await page.goto(base+'/profile');
  await page.getByLabel('Full name',{exact:true}).fill('Jordan Updated');
  await page.getByRole('button',{name:'Save changes'}).click();
  await page.waitForURL('**/profile');
  assert.equal(await page.getByLabel('Full name',{exact:true}).inputValue(),'Jordan Updated');
  await page.getByRole('button',{name:'Menu',exact:true}).click();
  await page.getByRole('button',{name:'Logout',exact:true}).click();
  await page.waitForURL(base+'/');
  checks.push('Profile edit and logout');
  await page.goto(base+'/login');
  await page.getByLabel('Email address',{exact:true}).fill('browser-admin@example.test');
  await page.getByLabel('Password',{exact:true}).fill(process.env.ASTRA_BROWSER_ADMIN_PASSWORD);
  await page.locator('button[type=submit]').click();
  await page.waitForURL('**/dashboard');
  for(const width of [1920,1440,1024,768,430,390,375]){
    await page.setViewportSize({width,height:1000});
    await page.goto(base+'/admin');
    const exceeds=await page.evaluate(()=>document.documentElement.scrollWidth>document.documentElement.clientWidth+2);
    if(exceeds)overflows.push({viewport:width,route:'/admin'});
  }
  await page.setViewportSize({width:1440,height:1000});
  await page.screenshot({path:path.join(out,'admin-1440.png'),fullPage:true});
  checks.push('Admin rendering at seven widths');
  await page.emulateMedia({reducedMotion:'reduce'});
  await page.goto(base+'/dashboard');
  assert.equal(await page.locator('.stat-card strong').first().evaluate(e=>getComputedStyle(e).animationName),'none');
  checks.push('Reduced motion');
  fs.writeFileSync(path.join(out,'results.json'),JSON.stringify({checks,errors:[...new Set(errors)],overflows},null,2));
  console.log(JSON.stringify({checks,errors:[...new Set(errors)],overflows},null,2));
  await browser.close();
  if(overflows.length || errors.filter(e=>!e.includes('fonts.googleapis')&&!e.includes('ERR_CERT_AUTHORITY_INVALID')).length)process.exitCode=1;
})().catch(e=>{console.error(e);process.exit(1)});
