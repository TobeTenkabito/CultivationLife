"""Compile sRGB color-mix to equivalent channel expressions for Android 12 WebView 91.

Channel variables follow the same cascade as their color variables, including DLC
and HP/MP accents. No theme is flattened into another theme's palette.
"""
import re

LITERAL = r'(?:\#[0-9a-fA-F]{3,8}|transparent|white|black|rgba?\([^()]+\))'
COLOR = r'(?:var\(--[\w-]+(?:\s*,\s*(?:var\(--[\w-]+\)|'+LITERAL+r'))?\)|'+LITERAL+r')'
MIX = re.compile(r'color-mix\(\s*in srgb\s*,\s*('+COLOR+r')\s*([\d.]+)%\s*,\s*('+COLOR+r')\s*\)')
DECL = re.compile(r'(--[\w-]+)\s*:\s*([^;{}]+)(?=[;}])')


def channels(color):
    color = color.strip()
    if color.startswith('var('):
        name,separator,fallback = color[4:-1].partition(',')
        name=name.strip()
        if separator:
            return tuple(f'var({name}-{c},{v})' for c,v in zip('rgba',channels(fallback)))
        return tuple(f'var({name}-{c})' for c in 'rgba')
    if color == 'transparent': return ('0','0','0','0')
    if color in ('white','black'): color = '#ffffff' if color == 'white' else '#000000'
    if color.startswith('#'):
        value = color[1:]
        if len(value) in (3,4): value = ''.join(c*2 for c in value)
        rgb = tuple(str(int(value[i:i+2],16)) for i in (0,2,4))
        return (*rgb, str(int(value[6:],16)/255) if len(value) == 8 else '1')
    if color.startswith('rgb'):
        values = tuple(s.strip() for s in color[color.index('(')+1:-1].split(','))
        return values if len(values) == 4 else (*values,'1')
    raise ValueError(f'Unsupported Android color: {color}')


def mixed(match):
    left, weight, right = match.groups()
    a, b = channels(left), channels(right)
    p = float(weight)/100
    q = 1-p
    if right == 'transparent':
        return (*a[:3],f'calc({a[3]} * {p:g})')
    alpha = f'({a[3]} * {p:g} + {b[3]} * {q:g})'
    rgb = tuple(f'calc(({a[i]} * {a[3]} * {p:g} + {b[i]} * {b[3]} * {q:g}) / {alpha})' for i in range(3))
    return (*rgb, f'calc{alpha}')


# The journey sheets use a single parent selector and explicit & children.
# Flatten only that subset, keeping declarations before the children in place.
NESTED = re.compile(r'([^{}]+)\{([^{}]*?)((?:\s*&[^{}]+\{[^{}]*\}\s*)+)\}')
CHILD = re.compile(r'(&[^{}]+)\{([^{}]*)\}')


def journey_css(css):
    def flatten(match):
        parent, declarations, children = (part.strip() for part in match.groups())
        rules = [parent + ' {' + declarations + '}'] if declarations else []
        for selector, body in CHILD.findall(children):
            rules.append(selector.replace('&', parent) + '{' + body + '}')
        return '\n' + '\n'.join(rules)

    css = re.sub(r'/\*.*?\*/', '', css, flags=re.S)
    # Gate every child in the action card's sole container block.
    css = re.sub(r'@container\s*\(max-width:640px\)\s*\{\s*([^{}]*#action-card)\s*\{',
                 r'@media all {\n\1.journey-narrow {', css)
    css = NESTED.sub(flatten, css)
    # Android's presentation adapter mirrors these exact states with classes.
    css = css.replace(':has(#action-card.hidden)', '.journey-paused.journey-home')
    css = css.replace(':has(.history-expanded,.filters-open)', '.journey-reading')
    css = css.replace(':not(:has(button:not(.hidden,[hidden])))', '.journey-empty')
    css = re.sub(r'(?<=[{;])(\s*)mask(-image)?:', r'\1-webkit-mask\2:', css)
    if re.search(r'&|@container|:has\(', css):
        raise ValueError('Unsupported journey layout rule for Android WebView')
    return css


def compile_css(css):
    if '.journey-home' in css or '--journey-scene:' in css:
        css = journey_css(css.replace('\r\n', '\n'))
    def declaration(match):
        key, value = match.groups()
        if MIX.fullmatch(value): values = mixed(MIX.fullmatch(value))
        elif re.fullmatch(COLOR, value.strip()): values = channels(value)
        else: return match.group(0)
        return match.group(0) + ''.join(f';{key}-{c}:{v}' for c,v in zip('rgba', values))
    css = DECL.sub(declaration, css)
    css = MIX.sub(lambda match:'rgba('+','.join(mixed(match))+')', css)
    if 'color-mix(' in css:
        raise ValueError('An unhandled color-mix expression requires an Android fallback')
    return css.replace('dvh','vh').replace('svh','vh')
