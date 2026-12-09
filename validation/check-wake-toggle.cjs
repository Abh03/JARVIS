const fs=require('fs');
const {chromium}=require('../tools/browser_runtime/node_modules/playwright');
(async()=>{
 const auth=fs.readFileSync('state/client-token','utf8').trim();
 const res=await fetch('http://127.0.0.1:18796/launch',{method:'POST',headers:{Authorization:'Bearer '+auth}});
 const {url}=await res.json();
 const browser=await chromium.launch({channel:'msedge',headless:true});
 const page=await browser.newPage({viewport:{width:1440,height:1000}});
 const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.goto(url);const toggle=page.getByRole('switch',{name:'Wake-word listening'});
 await toggle.waitFor();await page.waitForFunction(()=>!document.querySelector('#wake-toggle').disabled);
 console.log('Initial:',await page.locator('#wake-status').innerText());
 await toggle.uncheck();await page.waitForFunction(()=>!document.querySelector('#wake-toggle').disabled,{},{timeout:100000});
 console.log('After off:',await page.locator('#wake-status').innerText());
 if(!fs.existsSync('state/wake-disabled'))throw Error('Off preference missing');
 await page.reload();await page.waitForFunction(()=>!document.querySelector('#wake-toggle').disabled);
 if(await toggle.isChecked())throw Error('Off did not survive reload');
 await toggle.check();await page.waitForFunction(()=>!document.querySelector('#wake-toggle').disabled,{},{timeout:100000});
 console.log('After on:',await page.locator('#wake-status').innerText());
 if(fs.existsSync('state/wake-disabled'))throw Error('On preference not applied');
 await page.screenshot({path:'validation/wake-toggle.png',fullPage:true});
 console.log('JS errors:',errors);if(errors.length)throw Error('UI errors');
 await browser.close();
})().catch(e=>{console.error(e.message);process.exitCode=1});

