"""Submit the displayed risk for a visible rift, retaining invalid target tests."""
from cultivation_life.system import spatial


def opening_payload(game):
    return {'opening_revision': spatial.opening_quote(game)['opening_revision']}


def entry_payload(game, identity):
    request = {'target_id': identity}
    for row in spatial.public(game)['rifts']:
        if row['id'] == identity:
            request['entry_revision'] = row['entry_revision']
            break
    return request
