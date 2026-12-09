import asyncio
import pytest
from thin_jarvis.browser import MusicBrowser


@pytest.mark.parametrize('result_tag',['ytmusic-card-shelf-renderer','ytmusic-responsive-list-item-renderer'])
async def test_search_box_first_result_and_playback_identity(config,result_tag):
    """Exercise actual browser locators, navigation, first-result click and verification."""
    from playwright.async_api import async_playwright
    query='Hello & goodbye "by" Artist <literal>'
    home='''<ytmusic-search-box><input role="combobox"
        placeholder="Search songs, albums, artists, podcasts"
        onkeydown="if(event.key==='Enter')location.href='/search?'+new URLSearchParams({q:this.value})"></ytmusic-search-box>'''
    results='''<ytmusic-search-page>
      <div hidden><ytmusic-play-button-renderer role="button">Stale home item</ytmusic-play-button-renderer></div>
      <RESULT><a href="watch?v=first">First result</a>
        <ytmusic-play-button-renderer role="button" aria-label="Play First result"
          onclick="window.clicked=(window.clicked||0)+1;window.started=performance.now()">Play</ytmusic-play-button-renderer></RESULT>
      <RESULT><a href="watch?v=second">Second result</a>
        <ytmusic-play-button-renderer role="button" onclick="window.wrong=true">Play second</ytmusic-play-button-renderer></RESULT>
      </ytmusic-search-page><ytmusic-player-bar><span class="title">First result</span></ytmusic-player-bar>
      <div id="movie_player"></div><video></video>
      <script>
      document.querySelector('#movie_player').getVideoData=()=>({video_id:window.started?'first':'old'});
      Object.defineProperties(document.querySelector('video'),{
        paused:{get:()=>!window.started},ended:{get:()=>false},readyState:{get:()=>4},
        currentTime:{get:()=>window.started?(performance.now()-window.started)/1000:0}});
      </script>'''.replace('RESULT',result_tag)
    async with async_playwright() as pw:
        browser=await pw.chromium.launch(headless=True)
        try:
            page=await browser.new_page()
            async def route(request):
                await request.fulfill(content_type='text/html',body=results if '/search?' in request.request.url else home)
            await page.route('https://music.youtube.com/**',route)
            music=MusicBrowser(config);music.page=page
            async def connect():pass
            music.connect=connect
            assert await music.search(query,'voice')=='Playing First result; playback verified.'
            from urllib.parse import urlparse,parse_qs
            assert parse_qs(urlparse(page.url).query)['q']==[query]
            assert await page.evaluate('window.clicked')==1
            assert await page.evaluate('!!window.wrong') is False
        finally:await browser.close()


@pytest.mark.parametrize('matching_artist',[True,False])
async def test_artist_card_shuffles_once_and_requires_matching_channel(config,monkeypatch,matching_artist):
    from playwright.async_api import async_playwright
    from thin_jarvis.windows import OutcomeUnknown
    home='''<ytmusic-search-box><input role="combobox"
        onkeydown="if(event.key==='Enter')location.href='/search?'+new URLSearchParams({q:this.value})"></ytmusic-search-box>'''
    results='''<ytmusic-search-page><ytmusic-card-shelf-renderer>
      <div class="title"><a href="channel/artist123">Fixture Artist</a></div>
      <div class="subtitle">Artist • 100 monthly audience</div>
      <button aria-label="Shuffle" onclick="window.clicked=(window.clicked||0)+1;window.started=performance.now()">Shuffle</button>
      <ytmusic-responsive-list-item-renderer><a href="watch?v=nested">Featured track</a>
        <ytmusic-play-button-renderer role="button" onclick="window.wrong=true">Play Featured track</ytmusic-play-button-renderer>
      </ytmusic-responsive-list-item-renderer></ytmusic-card-shelf-renderer></ytmusic-search-page>
      <ytmusic-player-bar><span class="title">Collaboration track</span>
        <a href="channel/CHANNEL">Fixture Artist</a><a href="channel/collaborator">Another Artist</a>
      </ytmusic-player-bar><video></video><script>
      Object.defineProperties(document.querySelector('video'),{
        paused:{get:()=>!window.started},ended:{get:()=>false},readyState:{get:()=>4},
        currentTime:{get:()=>window.started?(performance.now()-window.started)/1000:0}});
      </script>'''.replace('CHANNEL','artist123' if matching_artist else 'unrelated')
    async with async_playwright() as pw:
        browser=await pw.chromium.launch(headless=True)
        try:
            page=await browser.new_page()
            async def route(request):
                await request.fulfill(content_type='text/html',body=results if '/search?' in request.request.url else home)
            await page.route('https://music.youtube.com/**',route)
            music=MusicBrowser(config);music.page=page
            async def connect():pass
            music.connect=connect
            if matching_artist:
                assert await music.search('Fixture Artist','voice')=='Playing Fixture Artist on shuffle; playback verified.'
            else:
                original=asyncio.sleep
                async def immediate(_):await original(0)
                monkeypatch.setattr('thin_jarvis.browser.asyncio.sleep',immediate)
                with pytest.raises(OutcomeUnknown,match='no click was repeated'):
                    await music.search('Fixture Artist','voice')
            assert await page.evaluate('window.clicked')==1
            assert await page.evaluate('!!window.wrong') is False
        finally:await browser.close()
