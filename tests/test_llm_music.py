import warnings
warnings.filterwarnings("ignore", category=DeprecationWarning, module="pydantic._internal._config")

import logging
import subprocess
import sys
import pytest
import llm_music
from click.testing import CliRunner
from click import Group


# --- parse_llm_playlist Tests ---
def test_parse_llm_playlist_artist_dash_title():
    response = """Radiohead - Karma Police
The Beatles - Here Comes The Sun
Pink Floyd - Comfortably Numb"""
    
    tracks = llm_music.parse_llm_playlist(response)
    assert len(tracks) == 3
    assert tracks[0] == {"artist": "Radiohead", "title": "Karma Police"}
    assert tracks[1] == {"artist": "The Beatles", "title": "Here Comes The Sun"}
    assert tracks[2] == {"artist": "Pink Floyd", "title": "Comfortably Numb"}


def test_parse_llm_playlist_title_by_artist():
    response = """Karma Police by Radiohead
Here Comes The Sun by The Beatles
Comfortably Numb by Pink Floyd"""
    
    tracks = llm_music.parse_llm_playlist(response)
    assert len(tracks) == 3
    assert tracks[0] == {"title": "Karma Police", "artist": "Radiohead"}
    assert tracks[1] == {"title": "Here Comes The Sun", "artist": "The Beatles"}
    assert tracks[2] == {"title": "Comfortably Numb", "artist": "Pink Floyd"}


def test_parse_llm_playlist_with_numbers():
    response = """1. Radiohead - Karma Police
2. The Beatles - Here Comes The Sun
3. Pink Floyd - Comfortably Numb"""
    
    tracks = llm_music.parse_llm_playlist(response)
    assert len(tracks) == 3
    assert tracks[0]["artist"] == "Radiohead"
    assert tracks[1]["artist"] == "The Beatles"


def test_parse_llm_playlist_with_bullets():
    response = """- Radiohead - Karma Police
* The Beatles - Here Comes The Sun
• Pink Floyd - Comfortably Numb"""
    
    tracks = llm_music.parse_llm_playlist(response)
    assert len(tracks) == 3


def test_parse_llm_playlist_empty():
    response = ""
    tracks = llm_music.parse_llm_playlist(response)
    assert tracks == []


def test_parse_llm_playlist_title_only():
    response = """Karma Police
Here Comes The Sun"""
    
    tracks = llm_music.parse_llm_playlist(response)
    assert len(tracks) == 2
    assert tracks[0] == {"title": "Karma Police", "artist": ""}
    assert tracks[1] == {"title": "Here Comes The Sun", "artist": ""}


# --- run_applescript Tests ---
def test_run_applescript_success(monkeypatch):
    def mock_run(*args, **kwargs):
        class Result:
            stdout = "test output"
            stderr = ""
            returncode = 0
        return Result()
    
    monkeypatch.setattr(subprocess, "run", mock_run)
    result = llm_music.run_applescript('tell application "Music" to get name')
    assert result == "test output"


def test_run_applescript_failure(monkeypatch, caplog):
    def mock_run(*args, **kwargs):
        raise subprocess.CalledProcessError(1, "osascript", stderr="error")
    
    caplog.set_level(logging.ERROR)
    monkeypatch.setattr(subprocess, "run", mock_run)
    result = llm_music.run_applescript('invalid script')
    assert result is None


# --- check_apple_music_available Tests ---
def test_check_apple_music_available_true(monkeypatch):
    def mock_run(*args, **kwargs):
        class Result:
            stdout = "Music"
            stderr = ""
            returncode = 0
        return Result()
    
    monkeypatch.setattr(subprocess, "run", mock_run)
    assert llm_music.check_apple_music_available() is True


def test_check_apple_music_available_false(monkeypatch):
    def mock_run(*args, **kwargs):
        raise subprocess.CalledProcessError(1, "osascript")
    
    monkeypatch.setattr(subprocess, "run", mock_run)
    assert llm_music.check_apple_music_available() is False


# --- generate_playlist Tests ---
class DummyResponse:
    def text(self):
        return "Radiohead - Karma Police\nThe Beatles - Here Comes The Sun"


class DummyModel:
    needs_key = False
    def prompt(self, prompt, system, temperature):
        return DummyResponse()


def test_generate_playlist(monkeypatch):
    monkeypatch.setattr(llm_music.llm, "get_model", lambda model: DummyModel())
    result = llm_music.generate_playlist("chill music")
    assert "Radiohead - Karma Police" in result
    assert "The Beatles - Here Comes The Sun" in result


# --- confirm_play Tests ---
def test_confirm_play_yes(monkeypatch):
    inputs = iter(["yes"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(inputs))
    result = llm_music.confirm_play(auto_yes=False)
    assert result is True


def test_confirm_play_no(monkeypatch):
    inputs = iter(["no"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(inputs))
    result = llm_music.confirm_play(auto_yes=False)
    assert result is False


def test_confirm_play_auto_yes():
    result = llm_music.confirm_play(auto_yes=True)
    assert result is True


def test_confirm_play_invalid_then_yes(monkeypatch):
    inputs = iter(["maybe", "yes"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(inputs))
    result = llm_music.confirm_play(auto_yes=False)
    assert result is True


# --- CLI Tests ---
def get_cli_group():
    cli = Group()
    llm_music.register_commands(cli)
    return cli


def test_music_cmd_show_only(monkeypatch):
    runner = CliRunner()
    monkeypatch.setattr(llm_music, "generate_playlist", lambda *args, **kwargs: "Radiohead - Karma Police\nThe Beatles - Here Comes The Sun")
    
    cli = get_cli_group()
    result = runner.invoke(cli, ["music", "chill", "vibes", "--show-only"])
    
    assert result.exit_code == 0
    assert "Generated playlist" in result.output
    assert "Radiohead" in result.output
    assert "--show-only mode" in result.output


def test_music_cmd_no_prompt():
    runner = CliRunner()
    cli = get_cli_group()
    result = runner.invoke(cli, ["music"])
    
    # Should fail because prompt is required
    assert result.exit_code != 0


def test_music_cmd_custom_tracks(monkeypatch):
    runner = CliRunner()
    
    captured_kwargs = {}
    def mock_generate(*args, **kwargs):
        captured_kwargs.update(kwargs)
        return "Radiohead - Karma Police"
    
    monkeypatch.setattr(llm_music, "generate_playlist", mock_generate)
    
    cli = get_cli_group()
    result = runner.invoke(cli, ["music", "test", "--tracks", "15", "--show-only"])
    
    assert result.exit_code == 0
    assert captured_kwargs.get("num_tracks") == 15


def test_music_cmd_apple_music_not_available(monkeypatch, caplog):
    caplog.set_level(logging.ERROR)
    runner = CliRunner()
    monkeypatch.setattr(llm_music, "check_apple_music_available", lambda: False)
    
    cli = get_cli_group()
    result = runner.invoke(cli, ["music", "test"])
    
    assert result.exit_code == 1
    assert "Apple Music is not available" in caplog.text


def test_music_cmd_with_confirmation_no(monkeypatch):
    runner = CliRunner()
    monkeypatch.setattr(llm_music, "check_apple_music_available", lambda: True)
    monkeypatch.setattr(llm_music, "generate_playlist", lambda *args, **kwargs: "Radiohead - Karma Police")
    monkeypatch.setattr("builtins.input", lambda _: "no")
    
    cli = get_cli_group()
    result = runner.invoke(cli, ["music", "test"])
    
    assert result.exit_code == 0
    assert "Playlist not played" in result.output


def test_display_playlist(capsys):
    tracks = [
        {"artist": "Radiohead", "title": "Karma Police"},
        {"artist": "The Beatles", "title": "Here Comes The Sun"},
    ]
    llm_music.display_playlist(tracks, "test prompt")
    
    captured = capsys.readouterr()
    assert "Radiohead - Karma Police" in captured.out
    assert "The Beatles - Here Comes The Sun" in captured.out
    assert "test prompt" in captured.out


def test_music_cmd_no_save_option(monkeypatch):
    """Test that --no-save flag uses play_tracks_directly instead of create_and_play_playlist."""
    runner = CliRunner()
    monkeypatch.setattr(llm_music, "check_apple_music_available", lambda: True)
    monkeypatch.setattr(llm_music, "generate_playlist", lambda *args, **kwargs: "Radiohead - Karma Police")
    
    play_directly_called = {"value": False}
    create_playlist_called = {"value": False}
    
    def mock_play_directly(tracks):
        play_directly_called["value"] = True
        return True
    
    def mock_create_playlist(name, tracks):
        create_playlist_called["value"] = True
        return True
    
    monkeypatch.setattr(llm_music, "play_tracks_directly", mock_play_directly)
    monkeypatch.setattr(llm_music, "create_and_play_playlist", mock_create_playlist)
    monkeypatch.setattr("builtins.input", lambda _: "yes")
    
    cli = get_cli_group()
    result = runner.invoke(cli, ["music", "test", "--no-save"])
    
    assert result.exit_code == 0
    assert play_directly_called["value"] is True
    assert create_playlist_called["value"] is False


def test_music_cmd_without_no_save_creates_playlist(monkeypatch):
    """Test that without --no-save, create_and_play_playlist is used."""
    runner = CliRunner()
    monkeypatch.setattr(llm_music, "check_apple_music_available", lambda: True)
    monkeypatch.setattr(llm_music, "generate_playlist", lambda *args, **kwargs: "Radiohead - Karma Police")
    
    play_directly_called = {"value": False}
    create_playlist_called = {"value": False}
    
    def mock_play_directly(tracks):
        play_directly_called["value"] = True
        return True
    
    def mock_create_playlist(name, tracks):
        create_playlist_called["value"] = True
        return True
    
    monkeypatch.setattr(llm_music, "play_tracks_directly", mock_play_directly)
    monkeypatch.setattr(llm_music, "create_and_play_playlist", mock_create_playlist)
    monkeypatch.setattr("builtins.input", lambda _: "yes")
    
    cli = get_cli_group()
    result = runner.invoke(cli, ["music", "test"])
    
    assert result.exit_code == 0
    assert play_directly_called["value"] is False
    assert create_playlist_called["value"] is True

