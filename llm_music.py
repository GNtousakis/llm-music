import click
import sys
import logging
import subprocess
import json
import re
import llm

logging.basicConfig(level=logging.INFO, format="%(message)s")


def run_applescript(script):
    """Execute an AppleScript and return the result."""
    try:
        result = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True,
            text=True,
            check=True
        )
        return result.stdout.strip()
    except subprocess.CalledProcessError as e:
        logging.error("AppleScript error: %s", e.stderr)
        return None


def check_apple_music_available():
    """Check if Apple Music app is available on the system."""
    script = '''
    tell application "System Events"
        return exists application process "Music"
    end tell
    '''
    # Just check if we can talk to Music app
    test_script = 'tell application "Music" to get name'
    try:
        subprocess.run(
            ["osascript", "-e", test_script],
            capture_output=True,
            text=True,
            check=True,
            timeout=5
        )
        return True
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return False


def search_and_play_track(track_name, artist_name=None):
    """Search for a track in Apple Music and add it to the play queue."""
    search_query = f"{artist_name} {track_name}" if artist_name else track_name
    # Escape quotes for AppleScript
    search_query = search_query.replace('"', '\\"')
    
    script = f'''
    tell application "Music"
        set searchResults to search playlist "Library" for "{search_query}"
        if (count of searchResults) > 0 then
            set foundTrack to item 1 of searchResults
            return name of foundTrack & " by " & artist of foundTrack
        else
            return "NOT_FOUND"
        end if
    end tell
    '''
    return run_applescript(script)


def play_tracks_directly(tracks):
    """Play tracks without saving - uses a temp playlist that's deleted after playback starts."""
    import time
    import random
    
    # Use a hidden-ish name that's unlikely to conflict
    temp_name = f".llm-temp-{random.randint(10000, 99999)}"
    
    # Create temp playlist and add tracks in one go per track
    create_script = f'''
    tell application "Music"
        make new playlist with properties {{name:"{temp_name}"}}
    end tell
    '''
    run_applescript(create_script)
    
    found_count = 0
    for track in tracks:
        track_name = track.get("title", "")
        artist_name = track.get("artist", "")
        
        if not track_name:
            continue
            
        search_query = f"{artist_name} {track_name}" if artist_name else track_name
        search_query = search_query.replace('"', '\\"')
        
        add_script = f'''
        tell application "Music"
            set searchResults to search playlist "Library" for "{search_query}"
            if (count of searchResults) > 0 then
                duplicate item 1 of searchResults to playlist "{temp_name}"
                return name of item 1 of searchResults & " by " & artist of item 1 of searchResults
            else
                return "NOT_FOUND"
            end if
        end tell
        '''
        
        result = run_applescript(add_script)
        if result and result != "NOT_FOUND":
            logging.info(f"  ✓ Found: {result}")
            found_count += 1
        else:
            logging.warning(f"  ✗ Not found in library: {artist_name} - {track_name}")
    
    if found_count == 0:
        run_applescript(f'tell application "Music" to delete playlist "{temp_name}"')
        logging.error("No tracks were found in your library.")
        return False
    
    # Play the playlist
    play_script = f'tell application "Music" to play playlist "{temp_name}"'
    run_applescript(play_script)
    
    # Brief pause to let playback start, then delete the playlist
    time.sleep(0.5)
    run_applescript(f'tell application "Music" to delete playlist "{temp_name}"')
    
    logging.info(f"\n🎵 Now playing {found_count} tracks (not saved to library)")
    return True


def create_and_play_playlist(playlist_name, tracks):
    """Create a new playlist and add tracks to it, then play."""
    # Escape the playlist name
    safe_name = playlist_name.replace('"', '\\"')
    
    # First, create the playlist
    create_script = f'''
    tell application "Music"
        try
            delete (every playlist whose name is "{safe_name}")
        end try
        set newPlaylist to make new playlist with properties {{name:"{safe_name}"}}
        return name of newPlaylist
    end tell
    '''
    result = run_applescript(create_script)
    if not result:
        logging.error("Failed to create playlist")
        return False
    
    logging.info(f"Created playlist: {result}")
    
    # Add each track to the playlist
    found_count = 0
    for track in tracks:
        track_name = track.get("title", "")
        artist_name = track.get("artist", "")
        
        if not track_name:
            continue
            
        search_query = f"{artist_name} {track_name}" if artist_name else track_name
        search_query = search_query.replace('"', '\\"')
        
        add_script = f'''
        tell application "Music"
            set searchResults to search playlist "Library" for "{search_query}"
            if (count of searchResults) > 0 then
                set foundTrack to item 1 of searchResults
                duplicate foundTrack to playlist "{safe_name}"
                return name of foundTrack & " by " & artist of foundTrack
            else
                return "NOT_FOUND"
            end if
        end tell
        '''
        
        result = run_applescript(add_script)
        if result and result != "NOT_FOUND":
            logging.info(f"  ✓ Added: {result}")
            found_count += 1
        else:
            logging.warning(f"  ✗ Not found in library: {artist_name} - {track_name}")
    
    if found_count == 0:
        logging.error("No tracks were found in your library.")
        return False
    
    # Play the playlist
    play_script = f'''
    tell application "Music"
        play playlist "{safe_name}"
        return "Playing"
    end tell
    '''
    
    result = run_applescript(play_script)
    if result:
        logging.info(f"\n🎵 Now playing playlist '{safe_name}' with {found_count} tracks")
        return True
    return False


def search_apple_music_catalog(query):
    """Search Apple Music catalog (requires Apple Music subscription)."""
    safe_query = query.replace('"', '\\"')
    
    script = f'''
    tell application "Music"
        set searchResults to search playlist "Library" for "{safe_query}"
        set resultList to {{}}
        repeat with aTrack in searchResults
            set end of resultList to (name of aTrack & " - " & artist of aTrack)
        end repeat
        return resultList as text
    end tell
    '''
    return run_applescript(script)


def parse_llm_playlist(response_text):
    """Parse the LLM response to extract track information."""
    tracks = []
    lines = response_text.strip().split("\n")
    
    for line in lines:
        line = line.strip()
        if not line:
            continue
        
        # Remove common list prefixes
        line = re.sub(r'^[\d]+[\.\)]\s*', '', line)
        line = re.sub(r'^[-*•]\s*', '', line)
        line = line.strip()
        
        if not line:
            continue
        
        # Try to parse "Artist - Title" or "Title by Artist" formats
        if " - " in line:
            parts = line.split(" - ", 1)
            if len(parts) == 2:
                # Could be "Artist - Title" or "Title - Artist"
                # We'll assume "Artist - Title" format
                tracks.append({"artist": parts[0].strip(), "title": parts[1].strip()})
        elif " by " in line.lower():
            parts = re.split(r'\s+by\s+', line, flags=re.IGNORECASE)
            if len(parts) == 2:
                tracks.append({"title": parts[0].strip(), "artist": parts[1].strip()})
        else:
            # Just treat the whole line as a track name
            tracks.append({"title": line, "artist": ""})
    
    return tracks


def generate_playlist(prompt, model=None, num_tracks=10, temperature=0.8):
    """Use LLM to generate a playlist based on the prompt."""
    from llm.cli import get_default_model
    from llm import get_key

    system_prompt = """You are a music expert creating playlists for Apple Music users.

CRITICAL RULES FOR SONG SELECTION:
1. Use the EXACT official song title - no live versions, remixes, covers, or alternate versions
2. Use the artist's most common/official name (e.g., "The Beatles" not "Beatles")
3. Avoid obscure artists - prefer mainstream or well-established artists in each genre
4. For older songs, choose versions by the original/most famous artist
5. Do NOT include featuring artists in the artist name unless essential

OUTPUT FORMAT - Use EXACTLY this format, one song per line:
Artist Name - Song Title

Examples of GOOD format:
Radiohead - Creep
Fleetwood Mac - Dreams
Kendrick Lamar - HUMBLE.

Examples of BAD format (avoid these):
Radiohead - Creep (Live)
Fleetwood Mac ft. Stevie Nicks - Dreams
kendrick lamar - humble

Output ONLY the song list. No explanations, numbering, or bullet points."""

    user_prompt = f"""Create a playlist of {num_tracks} songs for: {prompt}"""

    model_obj = llm.get_model(model or get_default_model())
    if model_obj.needs_key:
        model_obj.key = get_key("", model_obj.needs_key, model_obj.key_env_var)
    
    response = model_obj.prompt(
        user_prompt,
        system=system_prompt,
        temperature=temperature
    )
    
    return response.text().strip()


def display_playlist(tracks, prompt):
    """Display the generated playlist in a nice format."""
    click.echo(f"\n🎵 Generated playlist for: \"{prompt}\"\n")
    click.echo("-" * 50)
    for i, track in enumerate(tracks, 1):
        artist = track.get("artist", "Unknown")
        title = track.get("title", "Unknown")
        if artist:
            click.echo(f"  {i:2}. {artist} - {title}")
        else:
            click.echo(f"  {i:2}. {title}")
    click.echo("-" * 50)
    click.echo()


def confirm_play(auto_yes=False):
    """Ask user to confirm playing the playlist."""
    if auto_yes:
        return True
    while True:
        ans = input("Play this playlist in Apple Music? (yes/no): ").strip().lower()
        if ans in ("yes", "y"):
            return True
        elif ans in ("no", "n"):
            return False
        click.echo("Please enter 'yes' or 'no'.")


@llm.hookimpl
def register_commands(cli):
    @cli.command(name="music")
    @click.argument("prompt", nargs=-1, required=True)
    @click.option("-y", "--yes", is_flag=True, help="Play without prompting for confirmation")
    @click.option("--model", help="LLM model to use")
    @click.option("--tracks", "-n", type=int, default=10, help="Number of tracks to generate (default: 10)")
    @click.option("--temperature", type=float, default=0.8, help="Temperature for generation (default: 0.8)")
    @click.option("--playlist-name", "-p", help="Custom name for the playlist")
    @click.option("--show-only", is_flag=True, help="Only show the playlist, don't play it")
    @click.option("--no-save", is_flag=True, help="Play tracks without saving a playlist to your library")
    def music_cmd(prompt, yes, model, tracks, temperature, playlist_name, show_only, no_save):
        """Generate and play a playlist in Apple Music based on your prompt.
        
        Examples:
        
        \b
          llm music chill indie songs for a rainy day
          llm music workout motivation high energy
          llm music "90s hip hop classics"
          llm music jazz for late night coding --tracks 15
          llm music party hits --no-save
        """
        # Join prompt words into a single string
        prompt_text = " ".join(prompt)
        
        if not prompt_text:
            logging.error("Please provide a playlist prompt.")
            sys.exit(1)
        
        # Check if Apple Music is available (unless show-only mode)
        if not show_only and not check_apple_music_available():
            logging.error("Apple Music is not available. Make sure the Music app is installed.")
            logging.info("You can use --show-only to just see the generated playlist.")
            sys.exit(1)
        
        # Generate playlist using LLM
        click.echo("🤖 Generating playlist with AI...")
        try:
            response = generate_playlist(prompt_text, model=model, num_tracks=tracks, temperature=temperature)
        except Exception as e:
            logging.error(f"Failed to generate playlist: {e}")
            sys.exit(1)
        
        # Parse the response
        playlist_tracks = parse_llm_playlist(response)
        
        if not playlist_tracks:
            logging.error("Could not parse playlist from LLM response.")
            logging.info(f"Raw response:\n{response}")
            sys.exit(1)
        
        # Display the playlist
        display_playlist(playlist_tracks, prompt_text)
        
        if show_only:
            click.echo("(--show-only mode, not playing)")
            return
        
        # Confirm and play
        if confirm_play(auto_yes=yes):
            click.echo(f"\n📻 Searching your Apple Music library...")
            
            if no_save:
                # Play tracks directly without creating a playlist
                success = play_tracks_directly(playlist_tracks)
            else:
                # Generate playlist name if not provided
                if not playlist_name:
                    # Create a short name from the prompt
                    playlist_name = f"LLM: {prompt_text[:30]}" + ("..." if len(prompt_text) > 30 else "")
                
                success = create_and_play_playlist(playlist_name, playlist_tracks)
            
            if not success:
                logging.info("\nTip: Make sure the songs are in your Apple Music library.")
                logging.info("You may need to add them first or have an Apple Music subscription.")
                sys.exit(1)
        else:
            click.echo("Playlist not played.")
            sys.exit(0)

