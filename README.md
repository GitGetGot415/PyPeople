# PyPeople

PyPeople is a pixel-art social simulation built with Python and Pygame. Residents live in an apartment building and share a garden with an apple tree and a talking snake.

[Run from source](#run-from-source)

## Problem

Scripted dialogue trees limit players to a handful of prepared lines. When characters have the same replies ready each time, repeated encounters can feel predictable.

![A resident gives a scripted greeting](assets/docs/drawings/1.png)

## Solution

In PyPeople, players type what they want to say to a character. A language model generates the reply in context, so players can ask their own questions and take a conversation in different directions.

![A resident with placeholder text illustrating a model-generated reply](assets/docs/drawings/2.png)

## LLM conversations

A conversation starts with a topic or an opening line. For each generated reply, the model gets the speaker's personality, what they know, and what's already been said. In a conversation between residents, the speakers alternate until the exchange ends.

<img src="assets/docs/diagrams/Flowchart.png" width="520" alt="Conversation flowchart showing the reply loop and optional voice rewrite">

[Open the full-size flowchart](assets/docs/diagrams/Flowchart.png)

The game records dialogue. What gets said can change what residents believe, how they feel about each other, and what they promise to do. An optional rewrite gives speakers more distinct voices. The game uses the original dialogue to determine gameplay outcomes.

## Models and API

- **Local with Ollama.** Select an installed model in **Settings**. Tested options include `llama3`. See the [Ollama model notes](README_model_recommendations.md).
- **Online with an API key.** In **Settings**, choose Google Gemini, OpenAI, Anthropic Claude, or a custom OpenAI-compatible provider and enter your key.

![Two residents meet and an exclamation bubble appears above them](assets/docs/drawings/4.png)

## NPCs

- **Judy Judge** welcomes new arrivals and tells them about the garden, the apartment building, and how to get around.
- **Nachash Peyton**, the talking garden snake, tries to stir up distrust by sharing what it has seen and casting other residents' actions in a bad light.
- **Other residents** can come from the included character files, be randomly generated in **New Sim**, or be made in **Character Creator** and imported before you start.

![A resident and the garden snake gossip about someone taking ten apples](assets/docs/drawings/3.png)

## How NPCs decide what to do

### Seeking company or resting

The simulation uses rules based on needs such as hunger and sociability. Residents may seek someone to talk to when they feel sociable or head back to their rooms when they need rest.

![A resident considers what to do, with gears in a thought bubble](assets/docs/drawings/5.png)

### Gathering food

Residents can gather apples in the garden and eat them when they're hungry.

![A resident about to eat an apple](assets/docs/drawings/6.png)

### Making art and music

At home, residents can make pixel art or compose simple music. Open **Stats** → **Creations** to view their artwork and play their music.

## Try it out yourself

### Run from source

Use Python 3.11 or newer and run these commands from the project folder.

```sh
python -m pip install -r requirements.txt
python main.py
```

1. Open **Settings** and choose a [model provider](#models-and-api), then select **Save & Back**.
2. Select **New Sim** and choose **Spectator** or **Player**.
3. Set up your residents and select **Start game**.

### Spectator mode

Watch residents go about their day and strike up conversations on their own. Click a resident who's already talking to read the live exchange, or open **Stats** → **Conversations** to revisit recorded dialogue.

### Player mode

Explore the garden and apartment building. Click a resident or the snake to approach them, then try asking what they've seen in the garden. You can also visit the apple tree and gather apples.