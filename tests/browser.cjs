const {chromium} = require('playwright')
const fs = require('node:fs')
const path = require('node:path')
const assert = require('node:assert/strict')
const {randomUUID} = require('node:crypto')

async function test() {
  const browser = await chromium.launch()
  try {
    const page = await browser.newPage({ignoreHTTPSErrors:true, viewport:{width:1280, height:800}})
    const errors = []
    page.on('pageerror', e => errors.push(e.message))
    const cdp = await page.context().newCDPSession(page)
    await cdp.send('WebAuthn.enable')
    await cdp.send('WebAuthn.addVirtualAuthenticator', {options:{
      protocol:'ctap2', transport:'internal', hasResidentKey:true, hasUserVerification:true,
      isUserVerified:true, automaticPresenceSimulation:true,
    }})
    page.setDefaultTimeout(9000)
    await page.goto(process.argv[2])
    await page.locator('a[href="/account"]').click()
    await page.locator('#auth:not([inert])').waitFor()
    const address = randomUUID() + '@example.org'
    const password = randomUUID()
    const fill = (selector, text) => page.locator(selector).fill(text)
    const click = selector => page.locator(selector).click()
    const login = async () => {
      await fill('#login [name=email]', address)
      await fill('#login [name=password]', password)
      await click('#login > button')
    }
    await click('#register')
    await fill('#send input', address)
    await click('#send button')
    await page.locator('#password').waitFor()
    const mail = path.join(process.argv[3], 'mail')
    for (let i=0; i<100 && !fs.existsSync(mail); i++) await new Promise(resolve => setTimeout(resolve, 20))
    await fill('#password [name=code]', fs.readFileSync(mail, 'utf8'))
    await fill('#password [name=password]', password)
    await click('#password button')
    await login()
    await fill('#enroll input', password)
    await click('#enroll button[value=passkey]')
    await page.locator('#login').waitFor()
    await login()
    await click('#useKey')
    await page.locator('#dashboard').waitFor()
    assert.match(await page.locator('#factors').innerText(), /Passkeys 1/)
    await page.setViewportSize({width:375, height:850})
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    await click('#leave')
    await page.locator('#auth').waitFor()
    assert.deepEqual(errors, [])
  } finally { await browser.close() }
}
test().catch(error => { console.error(error); process.exitCode = 1 })
