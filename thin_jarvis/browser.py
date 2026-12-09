from __future__ import annotations
import asyncio,re
from urllib.parse import urlparse,parse_qs
from .windows import ActionError,OutcomeUnknown

class MusicBrowser:
    def __init__(self,c): self.c=c;self.pw=None;self.context=None;self.page=None;self.browser=None;self.pending={};self.lock=asyncio.Lock()
    async def connect(self):
        if self.c['ai'].get('browser_mcp_enabled'):
            from .brave_runtime import ensure_brave
            from playwright.async_api import async_playwright
            if not self.browser or not self.browser.is_connected():
                if self.pw:await self.pw.stop()
                self.pw=await async_playwright().start()
                self.browser=await self.pw.chromium.connect_over_cdp(await ensure_brave(self.c))
                self.context=self.browser.contexts[0]
            if not self.page or self.page.is_closed():
                self.page=next((p for p in self.context.pages if urlparse(p.url).netloc=='music.youtube.com'),None) or await self.context.new_page()
            await self.page.bring_to_front()
            return
        if not self.c['browser']['enabled']: raise ActionError('Music browser is disabled. Enable browser.enabled and run browser-login.')
        if self.context: return
        from playwright.async_api import async_playwright
        self.pw=await async_playwright().start()
        self.context=await self.pw.chromium.launch_persistent_context(self.c['browser']['profile_dir'],headless=self.c['browser']['headless'],args=['--remote-debugging-address=127.0.0.1'])
        self.page=self.context.pages[0] if self.context.pages else await self.context.new_page()
    async def login(self):
        async with self.lock:
            await self.connect();await self.page.goto('https://music.youtube.com/',wait_until='domcontentloaded')
            return 'JARVIS music browser opened. Sign in there; your login stays in this profile.'
    async def _verify(self,expected=None,video_id=None,artist_path=None):
        for _ in range(150):
            result=await self.page.evaluate('''() => {const v=document.querySelector('video');const bar=document.querySelector('ytmusic-player-bar');return {active:!!v&&!v.paused&&!v.ended&&v.readyState>=2,time:v?.currentTime||0,title:bar?.querySelector('.title')?.textContent?.trim()||'',id:document.querySelector('#movie_player')?.getVideoData?.()?.video_id||'',artists:Array.from(bar?.querySelectorAll('a[href]')||[]).map(a=>new URL(a.getAttribute('href'),location.origin).pathname),ad:!!document.querySelector('.ad-showing')}}''')
            if result['active'] and not result['ad'] and result['title']:
                if artist_path and artist_path not in result.get('artists',[]):await asyncio.sleep(.2);continue
                if video_id and result.get('id')!=video_id:await asyncio.sleep(.2);continue
                if expected and self._norm(expected)!=self._norm(result['title']): await asyncio.sleep(.2);continue
                await asyncio.sleep(.35)
                later=await self.page.evaluate("() => document.querySelector('video')?.currentTime || 0")
                if later>result['time']: return f'Playing {result["title"]}; playback verified.'
            await asyncio.sleep(.2)
        raise OutcomeUnknown('Playback could not be verified; no click was repeated')
    @staticmethod
    def _norm(s): return re.sub(r'\W+',' ',s.casefold()).strip()
    async def playlist(self,name):
        async with self.lock:
            url=self.c['playlists'].get(name)
            if not url: raise ActionError(f'Playlist {name} is not configured')
            await self.connect();await self.page.goto(url,wait_until='domcontentloaded')
            button=self.page.locator('ytmusic-responsive-header-renderer button[aria-label="Play"], ytmusic-detail-header-renderer button[aria-label="Play"]').first
            if not await button.count(): raise ActionError('Playlist play control unavailable; sign-in or page layout needs review')
            await button.click();return await self._verify()
    async def search(self,query,channel):
        """Search literally; shuffle a top artist card, otherwise play the first track."""
        async with self.lock:
            if not query.strip():raise ActionError('A song or artist name is required')
            await self.connect()
            from playwright.async_api import TimeoutError as PlaywrightTimeout
            try:
                await self.page.goto('https://music.youtube.com/',wait_until='domcontentloaded',timeout=20000)
                box=self.page.locator('ytmusic-search-box')
                field=box.get_by_role('combobox')
                if not await field.is_visible():
                    await box.get_by_role('button',name='Initiate search',exact=True).click(timeout=10000)
                await field.fill(query,timeout=10000)
                await field.press('Enter')
                await self.page.wait_for_url('**/search?**',timeout=15000)
                results=self.page.locator('ytmusic-search-page:visible')
                first=results.locator('ytmusic-card-shelf-renderer:visible, ytmusic-responsive-list-item-renderer:visible').first
                await first.wait_for(timeout=15000)
                artist=await first.evaluate('''el => {
                    if(el.tagName!=='YTMUSIC-CARD-SHELF-RENDERER' ||
                        !/^Artist(?:\\s|[•·]|$)/.test(el.querySelector('.subtitle')?.textContent.trim()||''))return null;
                    const link=el.querySelector('.title a[href^="channel/"]');
                    return link?{name:link.textContent.trim(),href:link.getAttribute('href')}:null;
                }''')
                if artist:
                    parsed=urlparse('https://music.youtube.com/'+artist['href'].lstrip('/'))
                    if parsed.netloc!='music.youtube.com' or not re.fullmatch(r'/channel/[A-Za-z0-9_-]+',parsed.path):
                        raise ActionError('First artist result is not a trusted artist channel')
                    artist_path=parsed.path
                    button=first.get_by_role('button',name='Shuffle',exact=True)
                    await button.wait_for(timeout=10000)
                else:
                    artist_path=None
                    button=results.locator('ytmusic-play-button-renderer:visible').first
                    await button.wait_for(timeout=15000)
                # Read the selected result before the click; never interpolate the query as code.
                song=None if artist else await button.evaluate('''el => {
                    const row=el.closest('ytmusic-card-shelf-renderer,ytmusic-responsive-list-item-renderer');
                    const link=row&&Array.from(row.querySelectorAll('a[href*="watch?v="]')).find(a=>a.textContent.trim());
                    return link?{title:link.textContent.trim(),href:link.getAttribute('href')}:null;
                }''')
                if not artist:
                    if not song:raise ActionError('First music result has no playable track; try including the artist')
                    parsed=urlparse('https://music.youtube.com/'+song['href'].lstrip('/'))
                    video_id=parse_qs(parsed.query).get('v',[''])[0]
                    if parsed.netloc!='music.youtube.com' or parsed.path!='/watch' or not video_id:
                        raise ActionError('First music result is not a trusted track')
            except PlaywrightTimeout as error:
                raise ActionError('Music search unavailable. Check sign-in, connection, or YouTube Music layout; no AI was called.') from error
            try:await button.click(timeout=10000)
            except Exception as error:
                raise OutcomeUnknown('Music play click was not confirmed; no click was repeated') from error
            if artist:
                await self._verify(artist_path=artist_path)
                return f'Playing {artist["name"]} on shuffle; playback verified.'
            return await self._verify(song['title'],video_id)
    async def choose(self,index,channel):
        async with self.lock:
            choices=self.pending.get(channel,[])
            if not 1<=index<=len(choices): raise ActionError('No matching pending music choice')
            song=choices[index-1];self.pending.pop(channel,None);return await self._play(song)
    async def _play(self,song):
        url='https://music.youtube.com/'+song['href'].lstrip('/')
        u=urlparse(url)
        if u.netloc!='music.youtube.com' or u.path!='/watch': raise ActionError('Untrusted music result URL')
        await self.page.goto(url,wait_until='domcontentloaded')
        # Navigation may autoplay. Click only if the player is still paused.
        await asyncio.sleep(.5)
        if await self.page.evaluate("() => !!document.querySelector('video')?.paused"):
            button=self.page.locator('ytmusic-player-bar #play-pause-button')
            if not await button.count(): raise ActionError('Music play control unavailable')
            await button.click()
        return await self._verify(song['title'])
    async def close(self):
        # CDP disconnection leaves the owner's shared browser and login intact.
        if self.context and not self.browser: await self.context.close()
        if self.pw: await self.pw.stop()
        self.pw=self.browser=self.context=self.page=None
