"""Validate the meaning of the complete route, including approach and tail."""
TURNS = {'turn_left', 'turn_right', 'u_turn'}


def validate_intent(route, action, authorized=None):
    # A task may declare the one turn it needs to reach a road where the goal exists.
    approach = set(route.get('approach_turns', []))
    turns = [m for m in route.get('movements', []) if m['action'] in TURNS and not m.get('road_bend')
             and m['connector'] not in approach and m['connector'] != route.get('underway_turn')]
    for movement in turns:
        if movement['connector'] != authorized or movement['action'] != action:
            raise ValueError('Route contains an unrequested junction maneuver')
    if len(turns) > 1:
        raise ValueError('One instruction cannot authorize multiple junction turns')
    route['intent'] = {'action': action, 'authorized_connector': authorized,
                       'unrequested_turns': 0, 'continuation': 'same_lane_corridor'}
    return route
