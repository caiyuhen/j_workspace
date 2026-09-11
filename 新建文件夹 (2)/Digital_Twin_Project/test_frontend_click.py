import asyncio
from playwright.async_api import async_playwright
from PIL import Image

# Create valid empty images
img = Image.new('RGB', (100, 100), color = 'white')
img.save('dummy1.png')
img.save('dummy2.png')

async def run():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()

        page.on("console", lambda msg: print(f"Browser console: {msg.text}"))
        page.on("pageerror", lambda err: print(f"Browser page error: {err}"))

        print("Navigating to login...")
        await page.goto("http://127.0.0.1:8000/login")
        
        print("Logging in...")
        await page.fill("#username", "admin")
        await page.fill("#password", "admin123")
        await page.click("button:has-text('登录')")
        
        print("Waiting for page load...")
        await page.wait_for_selector("h2:has-text('脊柱数字孪生多模态控制台')", timeout=10000)
        print("Logged in successfully.")
        
        print("Selecting workflow type...")
        await page.select_option("#workflow-type", "xray_only")
        
        print("Uploading images...")
        await page.set_input_files("#coronal-xray-upload", "dummy1.png")
        await page.set_input_files("#sagittal-xray-upload", "dummy2.png")
        
        print("Clicking compare button...")
        
        # Monitor network requests
        async def handle_request(route):
            if "/workflow/compare" in route.request.url:
                print(f"Network request to: {route.request.url}")
            await route.continue_()
            
        await page.route("**/*", handle_request)
        
        await page.click("#compare-btn")
        
        # Wait a bit for things to happen
        await asyncio.sleep(5)
        
        # check status message
        status = await page.locator("#status-msg").text_content()
        print(f"Status message: {status}")
        
        await browser.close()

asyncio.run(run())
