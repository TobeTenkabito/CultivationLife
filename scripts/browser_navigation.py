"""Use a visible desktop control or reveal it through the compact categories."""
def navigation_locator(page, selector):
    target=page.locator(selector)
    if target.is_visible():
        return target
    group=target.evaluate('node=>node.dataset.navigationGroup')
    if group:
        if page.locator('#navigation-menu').evaluate('node=>node.open'):
            tab=page.locator(f'[data-navigation-tab="{group}"]')
            if tab.get_attribute('aria-selected')!='true':
                tab.click()
        else:
            page.locator(f'[data-navigation-category="{group}"]').click()
        page.wait_for_function('document.querySelector("#navigation-menu").open')
    return target


def reveal_subpage(page, target):
    """Reveal the actual target by clicking its owning parallel-page tab."""
    profile = target.locator('xpath=ancestor-or-self::section[contains(@class,"profile-page") and @hidden]')
    if profile.count():
        page.locator(f'#profile-nav [aria-controls="{profile.get_attribute("id")}"]').click()
    for _ in range(200):
        info=target.evaluate('''node=>{let hidden=null;for(let n=node;n;n=n.parentElement)if(n.hasAttribute('data-page-hidden'))hidden=n;if(!hidden){for(let n=node;n;n=n.parentElement)if(n.hasAttribute('data-list-page-hidden'))hidden=n;if(!hidden)return null;const list=hidden.closest('.paginated-list'),nav=list?.querySelector(':scope>.list-pagination')||list?.previousElementSibling;if(!nav?.matches('.list-pagination'))return null;const current=list.querySelector(':scope>[data-list-page]:not([data-list-page-hidden]):not(.hidden)'),delta=Number(hidden.dataset.listPage)>Number(current?.dataset.listPage||0)?1:0;const button=nav.querySelectorAll('button')[delta];if(!button||button.disabled)return 'pending';document.querySelectorAll('[data-test-reveal-tab]').forEach(n=>n.removeAttribute('data-test-reveal-tab'));button.setAttribute('data-test-reveal-tab','1');return true;}let host=hidden.parentElement;while(host&&!host.querySelector(':scope>.panel-page-tabs'))host=host.parentElement;if(!host)return null;const tab=[...host.querySelector(':scope>.panel-page-tabs').children].find(b=>b.dataset.subpage===hidden.dataset.pageName);if(!tab)return null;document.querySelectorAll('[data-test-reveal-tab]').forEach(n=>n.removeAttribute('data-test-reveal-tab'));tab.setAttribute('data-test-reveal-tab','1');return true;}''')
        if not info:return target
        if info=='pending':
            page.wait_for_timeout(50)
            continue
        page.locator('[data-test-reveal-tab]').click()
    raise AssertionError('Subpage nesting did not resolve')


def click_control(target, **kwargs):
    """Old module tests now enter the selected module through its visible tab."""
    reveal_subpage(target.page, target)
    expanded=target.evaluate("n=>n.tagName==='SUMMARY'&&n.parentElement.hasAttribute('data-page-name')&&n.parentElement.open")
    if not expanded:target.click(**kwargs)


def set_theme(page, theme):
    """Switch through the real dialog while respecting full-screen panels."""
    opened=[]
    for panel in page.locator('.utility-panel.panel-open').all():
        if panel.is_visible():
            name=panel.get_attribute('id').removesuffix('-card')
            opened.append(name)
            page.locator(f'#{name}-toggle').click()
    page.locator('#theme-open').click()
    if page.evaluate('GameThemes.preferences.pixel_art'):
        palette = 'dark' if theme in ('b', 'd', 'dark') else 'light'
        page.locator(f'[data-theme-picker=dialog] [data-pixel-theme-choice={palette}]').click()
    else:
        page.locator(f'[data-theme-picker=dialog] [data-theme-choice={theme}]').click()
    page.evaluate('GameThemes.saved')
    page.locator('[data-close-dialog=theme-dialog]').click()
    for name in opened:
        navigation_locator(page,f'[data-panel-target={name}]').click()
