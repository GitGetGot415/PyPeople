# PyPeople

PyPeople is a pixel-art social simulation built with Python and Pygame. In **Player** mode, you explore a garden and apartment building and type your own replies to residents. In **Spectator** mode, you watch residents go about their day and talk to each other. You can create your own residents or start with the included cast.

## How conversations work

The language model writes one reply at a time using the speaker’s personality, what they know, and the conversation so far. The game records conversations, and what gets said can change what residents believe, how they feel about each other, and what they promise to do. An optional rewrite gives speakers more distinct voices while preserving the original gameplay outcomes.

![A resident delivers a scripted greeting](assets/docs/drawings/1.png) ![The same resident illustrates a model-generated reply](assets/docs/drawings/2.png)

![A resident and the garden snake gossip about someone taking ten apples](assets/docs/drawings/3.png)

![Flowchart showing how the app builds a conversation one reply at a time and can optionally rewrite it when it ends](assets/docs/diagrams/Flowchart.png)

## What residents do on their own

Game rules use needs such as hunger and sociability to decide when residents seek company, gather or eat apples, or go home to rest. While at home, residents can also make pixel art or compose simple music.

![Two residents meet](assets/docs/drawings/4.png) ![A resident thinks about what to do](assets/docs/drawings/5.png) ![A resident eats an apple](assets/docs/drawings/6.png)

## Run from source

With Python 3.11 or newer, run these commands from the project folder.

```sh
python -m pip install -r requirements.txt
python main.py
```

In **Settings**, select an installed Ollama model for local generation or enter an API key for an online provider. Then choose **New Sim** to start.

[Code overview](README_architecture.md) · [Ollama model notes](README_model_recommendations.md)
