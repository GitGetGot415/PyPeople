"""Authored dialogue and context for Judy's arrival welcomes."""

from constants import SNAKE_NAME


SNAKE_PLACE_CLAIM = "purgatory"
SNAKE_ROLE_CLAIM = "divine messenger"

FIRST_WELCOME = (
    "Oh! Hi, I'm {name}. Sorry, I wasn't expecting anyone else to come up in the elevator. "
    "I arrived here {arrival_time}, and you're the first other person I've spoken to here, aside from the snake. "
    f"It called this place {SNAKE_PLACE_CLAIM}. I don't know what to make of that, but after being "
    f"on my own for a while, I started wondering whether it was just for me. My own private {SNAKE_PLACE_CLAIM}. "
    "Though I suppose all those empty rooms should have been a clue that someone else might turn up. "
    "I feel a little silly now. Mostly relieved, honestly. It's good to have someone else here. "
    "I've looked through every nook and cranny in this world, and aside from this apartment building and the garden outside... "
    "There genuinely appears to be nothing else. This is it. "
    "Anyways, how are you holding up?"
)

LAYOUT_DIRECTIONS = (
    "You have a room in this building, should be pretty obvious where that is. "
    "To your left is the elevator. You can use that to go to the top or the bottom floor. "
    "The garden is outside through the first-floor exit on your right. "
    "There's an apple tree there, and you can pick from it when there's fruit. "
)

SECOND_WELCOME = (
    "Oh, hello! I'm {name}. You're the second person I've met here. "
    "I was very suprised when I met the first. Seeing you makes me wonder how many more of us might turn up. "
    "I've had a look around, so I can at least help you get your bearings. "
    + LAYOUT_DIRECTIONS
    + "I still don't know how any of us got here. How are you holding up?"
)

LAYOUT_WELCOME = (
    "Hi, I'm {name}. Arriving here can be a lot to take in. "
    "I'm sure you're somewhat confused about what's going on here, but worry not! I can help with that. "
    + LAYOUT_DIRECTIONS
    + "That's all I've found here, the building and the garden. "
    "I don't know why we're here, or how to leave. How are you holding up?"
)

PLAYER_WELCOME_REASON = (
    "Start our first conversation: greet the player and discuss arriving here. "
    "We have not met before; their floating tag already shows their name."
)
ORIENTATION_TOPIC = (
    "Welcome {newcomer} and explain the known garden, apartment rooms and routes. "
    "Do not propose exploring for discoveries."
)
ORIENTATION_OPENING_TASK = (
    "Welcome the newcomer and explain the known garden, apartment layout and practical routes. "
    "Give concrete layout details now; this is the first welcome explanation, not a repeated tour or earlier conversation. "
    "Use only your supplied familiarity and what has actually been said in this conversation. "
    "Do not suggest exploring for clues, new places or exits. "
    "Names are visible on floating tags. The cause of arrival and a way back to the former world remain unknown."
)
ORIENTATION_REPLY_TASK = (
    "Answer the partner's actual point about arrival or surroundings and respond to their practical suggestion. "
    "If they report something they heard or saw, keep that experience attributed to them. "
    "Use visible name tags without requiring introductions."
)

STARTING_ENCOUNTER_SUMMARY = (
    f"{{resident}} met {SNAKE_NAME}, the python wandering the garden, before meeting anyone else here. "
    "No apple was taken. "
    f"{SNAKE_NAME} described itself as a {SNAKE_ROLE_CLAIM} and called this place {SNAKE_PLACE_CLAIM}; "
    "{resident} heard these claims without knowing whether they are true."
)
STARTING_EXPERIENCE = (
    f"The snake being referred to is {SNAKE_NAME}, the python wandering the garden. "
    "There is only one snake here, not a separate snake and a human resident. "
    f"Before you met another human here, you spoke with {SNAKE_NAME}. You read its floating name tag. "
    f"It said it was a {SNAKE_ROLE_CLAIM} and called this place {SNAKE_PLACE_CLAIM}. You already know it speaks. "
    "You took no apple in that meeting. You may still doubt its divine claims."
)


def welcome_text(name, people_met, days_here):
    openings = (FIRST_WELCOME, SECOND_WELCOME, LAYOUT_WELCOME)
    opening = openings[min(people_met, len(openings) - 1)]
    arrival_time = {0: "earlier today", 1: "yesterday"}.get(days_here, "before you did")
    return opening.format(name=name, arrival_time=arrival_time)
