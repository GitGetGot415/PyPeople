"""Application scenarios for optional conversation reviews, without provider calls."""


from types import SimpleNamespace

from review_paths import configure_imports

configure_imports()

from application.conversation_session import ConversationSession
from application.app import Application
from ui.screens.game import GameScreen
from ai.requests import RequestManager
from ui.screens.stats import StatsScreen


def conversation_application(world, *, screen="game", session_id=1, requests=None,
                             voice_rewrites=True, dialogue_validation=True):
    app = Application.__new__(Application)
    app.creative_requests = {}
    app.simulation, app.screen, app.session_id = world, screen, session_id
    app.requests = requests if requests is not None else RequestManager()
    if requests is None:
        from ai.debug import DebugLogs
        from pathlib import Path
        app.requests.debug_logs = DebugLogs(Path(__file__).parent / "artifacts" / "conversation_logs")
    from ai.online import load_profiles
    app.provider, app.ollama_model = "ollama", "offline"
    app.online_provider = "gemini"
    app.online_profiles = load_profiles(None)
    app.online_keys = {provider: "" for provider in app.online_profiles}
    app.voice_rewrites, app.dialogue_validation = voice_rewrites, dialogue_validation
    app.npc_trait_mode = "normal"
    app.conversations = ConversationSession(world, app.requests, session_id=session_id,
        provider=app.provider, api_key=app.api_key, ollama_model=app.ollama_model,
        voice_rewrites=voice_rewrites, dialogue_validation=dialogue_validation, online_config=app.online_config)
    app.original_dialogue = False
    app.font = SimpleNamespace(size=lambda text: (len(text) * 8, 16))
    app.game, app.stats = GameScreen(app.requests.max_requests), StatsScreen()
    app.game.app = app
    app.settings = SimpleNamespace(update=lambda dt: None)
    app.character = SimpleNamespace(update=lambda dt: None)
    app.save_name_refresh_remaining = 100
    for npc in world.npcs:
        npc.sprite_size = (32, 48)
    return app


def player_application(world):
    from simulation.player import can_claim, start_approach, update_interaction

    app = conversation_application(world)
    app.requests.submit = lambda *args, **kwargs: True
    if can_claim(world) and not world.npcs[0].busy:
        start_approach(world, world.npcs[0], incoming=bool(world.npcs[0].player_call))
        update_interaction(world, 10)
    app.small_font = SimpleNamespace(size=lambda text: (len(text) * 8, 16), get_linesize=lambda: 16)
    app.name_tag_font = SimpleNamespace(size=lambda text: (len(text) * 6, 12))
    world.player.world = world
    return app


