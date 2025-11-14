import asyncio
import sys
import threading
import time
import pyaudio  # For real-time audio playback
import tkinter as tk
from tkinter import ttk
from google import genai
from google.genai import types

# --- ⚠️ SET YOUR API KEY HERE ---
# Get your key from https://aistudio.google.com/app/apikey
API_KEY = "AIzaSyDlA13qNVzfxAd65ljCjRM3kYVK2tHbqMk"
# ---------------------------------

# --- 🎧 AUDIO CONFIGURATION ---
PYAUDIO_FORMAT = pyaudio.paInt16
CHANNELS = 2
RATE = 48000
BUFFER_SIZE = 4096

# --- Enum Mappings ---
SCALE_MAP = {
    "Model Decides": types.Scale.SCALE_UNSPECIFIED,
    "C major / A minor": types.Scale.C_MAJOR_A_MINOR,
    "D♭ major / B♭ minor": types.Scale.D_FLAT_MAJOR_B_FLAT_MINOR,
    "D major / B minor": types.Scale.D_MAJOR_B_MINOR,
    "E♭ major / C minor": types.Scale.E_FLAT_MAJOR_C_MINOR,
    "E major / C♯/D♭ minor": types.Scale.E_MAJOR_D_FLAT_MINOR,
    "F major / D minor": types.Scale.F_MAJOR_D_MINOR,
    "G♭ major / E♭ minor": types.Scale.G_FLAT_MAJOR_E_FLAT_MINOR,
    "G major / E minor": types.Scale.G_MAJOR_E_MINOR,
    "A♭ major / F minor": types.Scale.A_FLAT_MAJOR_F_MINOR,
    "A major / F♯/G♭ minor": types.Scale.A_MAJOR_G_FLAT_MINOR,
    "B♭ major / G minor": types.Scale.B_FLAT_MAJOR_G_MINOR,
    "B major / G♯/A♭ minor": types.Scale.B_MAJOR_A_FLAT_MINOR,
}

MODE_MAP = {
    "Quality": types.MusicGenerationMode.QUALITY,
    "Diversity": types.MusicGenerationMode.DIVERSITY,
    "Vocalization": types.MusicGenerationMode.VOCALIZATION,
}

# --- Asyncio Audio Receiver ---
async def receive_audio(session, stream, app_instance):
    """
    Background task to receive audio from Lyria and play it.
    Also updates the GUI on error.
    """
    print("Audio receiver started...")
    try:
        while True:
            async for message in session.receive():
                if message.server_content.audio_chunks:
                    audio_data = message.server_content.audio_chunks[0].data
                    # Write audio data to the PyAudio stream
                    stream.write(audio_data)
            
            await asyncio.sleep(10**-12) 
    except asyncio.CancelledError:
        print("Audio receiver stopping...")
    except Exception as e:
        error_msg = f"Error in audio receiver: {e}"
        print(error_msg)
        if "1011" in str(e) or "timeout" in str(e).lower() or "unavailable" in str(e).lower():
            app_instance.status_var.set("Error: Connection lost. Will retry...")
        else:
            app_instance.status_var.set(f"Error: {e}")
        # Signal the main async loop to quit (which triggers the retry logic)
        if app_instance.quit_event:
            app_instance.async_loop.call_soon_threadsafe(app_instance.quit_event.set)

# --- Asyncio Main Function (runs in a separate thread) ---
async def async_main(app_instance, stream):
    """
    The main asyncio coroutine that connects to Lyria
    and waits for the quit signal.
    """
    app_instance.quit_event = asyncio.Event()
    
    # Store the initial config object from the GUI
    app_instance.current_config = app_instance._build_config_from_gui()
    
    client = genai.Client(
        api_key=API_KEY, 
        http_options={'api_version': 'v1alpha'}
    )
    
    app_instance.status_var.set("Connecting to Lyria (v1alpha)...")
    
    try:
        async with (
            client.aio.live.music.connect(model='models/lyria-realtime-exp') as session,
            asyncio.TaskGroup() as tg,
        ):
            # Share the session with the GUI
            app_instance.session = session
            
            # Start the audio receiver
            tg.create_task(receive_audio(session, stream, app_instance))

            # Set initial prompts from the GUI
            initial_prompts = app_instance._get_prompts_from_gui()
            
            await session.set_weighted_prompts(prompts=initial_prompts)
            
            # Set initial config from the GUI
            await session.set_music_generation_config(
                config=app_instance.current_config
            )
            
            # Start playback
            await session.play()
            
            app_instance.status_var.set("Connected! Music streaming.")
            
            # Wait for the quit signal (from window close)
            await app_instance.quit_event.wait()
            
            print("Shutting down tasks...")

    except Exception as e:
        error_msg = f"Error during connection: {e}"
        print(error_msg)
        app_instance.status_var.set(str(error_msg)) # Show 404s, etc.
    finally:
        app_instance.session = None
        app_instance.status_var.set("Disconnected.")
        print("Async main finished.")

def start_asyncio_thread(app_instance, stream):
    """
    Creates and runs the asyncio event loop in a new thread.
    Manages auto-reconnection.
    """
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    
    # Share the loop with the GUI thread
    app_instance.async_loop = loop
    
    while app_instance.is_running:
        try:
            # Run the main async connection logic
            loop.run_until_complete(async_main(app_instance, stream))
            
            if not app_instance.is_running:
                print("Shutdown signal received. Exiting async thread.")
                break # User is closing the app

            print("Async main finished unexpectedly. Retrying in 10s...")
            app_instance.status_var.set("Connection lost. Retrying in 10s...")
            
            for _ in range(100): # 100 * 0.1s = 10s
                if not app_instance.is_running:
                    break
                time.sleep(0.1)

        except Exception as e:
            print(f"Critical error in async thread manager: {e}")
            if app_instance.is_running:
                app_instance.status_var.set("Critical error. Retrying in 5s...")
                time.sleep(5) 
    
    loop.close()
    print("Asyncio thread finished.")

# --- Tkinter GUI Application ---
class LyriaGUI:
    def __init__(self, root, stream, pyaudio_instance):
        self.root = root
        self.stream = stream
        self.p = pyaudio_instance
        self.root.title("Lyria RealTime Playground")
        self.root.geometry("550x850") # Increased height for new params

        # --- Async/Thread communication ---
        self.async_loop = None
        self.quit_event = None
        self.session = None
        self.current_config = None 
        self.is_running = True 
        self.smooth_thread = None

        # --- GUI Variables ---
        self.status_var = tk.StringVar(value="Initializing...")
        
        # --- New QoL Variables ---
        self.live_mode_var = tk.BooleanVar(value=False)
        self.smooth_mode_var = tk.BooleanVar(value=False)
        self.smooth_steps_var = tk.StringVar(value="5")
        self.smooth_delay_var = tk.StringVar(value="0.1")

        # --- Parameter variables ---
        self.scale_var = tk.StringVar(value="Model Decides")
        self.mode_var = tk.StringVar(value="Quality")
        
        self.bpm_var = tk.DoubleVar(value=120)
        self.guidance_var = tk.DoubleVar(value=4.0)
        self.density_var = tk.DoubleVar(value=0.5)
        self.brightness_var = tk.DoubleVar(value=0.5)
        self.temp_var = tk.DoubleVar(value=1.1)
        self.top_k_var = tk.DoubleVar(value=40)
        
        self.seed_var = tk.StringVar(value="0") # 0 = random
        
        self.mute_bass_var = tk.BooleanVar(value=False)
        self.mute_drums_var = tk.BooleanVar(value=False)
        self.only_bass_drums_var = tk.BooleanVar(value=False)
        
        # --- Build GUI ---
        self.setup_gui()
        
        # --- Start Async Thread ---
        threading.Thread(
            target=start_asyncio_thread,
            args=(self, self.stream),
            daemon=True
        ).start()

        # --- Handle Window Close ---
        self.root.protocol("WM_DELETE_WINDOW", self.on_closing)
        
        # --- Bind variables for Live Mode ---
        self.bind_live_updates()

    def setup_gui(self):
        # --- Status Bar ---
        status_label = ttk.Label(self.root, textvariable=self.status_var, relief=tk.SUNKEN, anchor="w", padding=5)
        status_label.pack(side="bottom", fill="x")

        # --- Main Frame ---
        main_frame = ttk.Frame(self.root, padding=10)
        main_frame.pack(fill="both", expand=True)

        # --- Playback Controls ---
        playback_frame = ttk.LabelFrame(main_frame, text="Playback", padding=10)
        playback_frame.pack(fill="x", pady=5)
        
        btn_play = ttk.Button(playback_frame, text="Play", command=self.on_play)
        btn_play.pack(side="left", fill="x", expand=True, padx=5)
        
        btn_pause = ttk.Button(playback_frame, text="Pause", command=self.on_pause)
        btn_pause.pack(side="left", fill="x", expand=True, padx=5)
        
        btn_stop = ttk.Button(playback_frame, text="Stop", command=self.on_stop)
        btn_stop.pack(side="left", fill="x", expand=True, padx=5)

        # --- Prompts Frame ---
        prompts_frame = ttk.LabelFrame(main_frame, text="Prompts", padding=10)
        prompts_frame.pack(fill="x", pady=5)
        
        # --- Scrollable Canvas for Prompts ---
        prompt_canvas_frame = ttk.Frame(prompts_frame)
        prompt_canvas_frame.pack(fill="x", expand=True)
        
        prompt_canvas = tk.Canvas(prompt_canvas_frame, height=180)
        prompt_scrollbar = ttk.Scrollbar(prompt_canvas_frame, orient="vertical", command=prompt_canvas.yview)
        
        self.prompt_rows_frame = ttk.Frame(prompt_canvas) # This is the frame we add rows to
        
        self.prompt_rows_frame.bind(
            "<Configure>",
            lambda e: prompt_canvas.configure(
                scrollregion=prompt_canvas.bbox("all")
            )
        )
        
        prompt_canvas.create_window((0, 0), window=self.prompt_rows_frame, anchor="nw")
        prompt_canvas.configure(yscrollcommand=prompt_scrollbar.set)
        
        prompt_canvas.pack(side="left", fill="x", expand=True)
        prompt_scrollbar.pack(side="right", fill="y")
        # --- End Scrollable Canvas ---
        
        prompt_controls_frame = ttk.Frame(prompts_frame)
        prompt_controls_frame.pack(fill="x", pady=5)
        
        btn_add_prompt = ttk.Button(prompt_controls_frame, text="Add Prompt", command=self.add_prompt_row)
        btn_add_prompt.pack(side="left")
        
        btn_submit_prompts = ttk.Button(prompt_controls_frame, text="Submit Prompts", command=self.on_submit_prompts)
        btn_submit_prompts.pack(side="right")
        
        # --- Add default prompt rows ---
        default_prompts = ['Chiptune', 'Bossa Nova', 'Punchy Kick', 'Shoegaze', 'Lush Strings', 'Orchestral']
        for p in default_prompts:
            self.add_prompt_row(p, 1.0)

        # --- Parameters Frame ---
        params_frame = ttk.LabelFrame(main_frame, text="Parameters", padding=10)
        params_frame.pack(fill="x", expand=True, pady=5)
        
        # --- QoL Controls (Live/Smooth) ---
        qol_frame = ttk.Frame(params_frame)
        qol_frame.pack(fill="x", expand=True, pady=2)
        
        live_check = ttk.Checkbutton(qol_frame, text="Live Mode (Auto-Submit)", variable=self.live_mode_var)
        live_check.pack(side="left", padx=5)
        
        smooth_check = ttk.Checkbutton(qol_frame, text="Smooth Mode", variable=self.smooth_mode_var)
        smooth_check.pack(side="left", padx=5)

        smooth_steps_entry = ttk.Entry(qol_frame, textvariable=self.smooth_steps_var, width=3)
        smooth_steps_entry.pack(side="right", padx=(0,5))
        ttk.Label(qol_frame, text="Steps:").pack(side="right")
        
        smooth_delay_entry = ttk.Entry(qol_frame, textvariable=self.smooth_delay_var, width=4)
        smooth_delay_entry.pack(side="right", padx=(5,5))
        ttk.Label(qol_frame, text="Delay(s):").pack(side="right")
        
        ttk.Separator(params_frame, orient="horizontal").pack(fill="x", pady=10)
        # --- End QoL Controls ---
        
        # --- Dropdowns ---
        dropdown_frame = ttk.Frame(params_frame)
        dropdown_frame.pack(fill="x", expand=True, pady=2)
        
        ttk.Label(dropdown_frame, text="Scale:", width=12).pack(side="left")
        scale_menu = ttk.Combobox(dropdown_frame, textvariable=self.scale_var, values=list(SCALE_MAP.keys()), state="readonly")
        scale_menu.pack(fill="x", expand=True, side="left", padx=5)
        
        ttk.Label(dropdown_frame, text="Mode:", width=6).pack(side="left")
        mode_menu = ttk.Combobox(dropdown_frame, textvariable=self.mode_var, values=list(MODE_MAP.keys()), state="readonly")
        mode_menu.pack(fill="x", expand=True, side="left", padx=5)

        # --- Sliders ---
        self.add_slider(params_frame, "BPM:", self.bpm_var, 60, 200, is_int=True)
        self.add_slider(params_frame, "Guidance:", self.guidance_var, 0.0, 6.0)
        self.add_slider(params_frame, "Density:", self.density_var, 0.0, 1.0)
        self.add_slider(params_frame, "Brightness:", self.brightness_var, 0.0, 1.0)
        self.add_slider(params_frame, "Temperature:", self.temp_var, 0.0, 3.0)
        self.add_slider(params_frame, "Top K:", self.top_k_var, 1, 1000, is_int=True)
        
        # --- Checkboxes ---
        check_frame = ttk.Frame(params_frame)
        check_frame.pack(fill="x", pady=5)
        ttk.Checkbutton(check_frame, text="Mute Bass", variable=self.mute_bass_var).pack(side="left", padx=5, expand=True)
        ttk.Checkbutton(check_frame, text="Mute Drums", variable=self.mute_drums_var).pack(side="left", padx=5, expand=True)
        ttk.Checkbutton(check_frame, text="Only Bass/Drums", variable=self.only_bass_drums_var).pack(side="left", padx=5, expand=True)
        
        # --- Seed ---
        seed_frame = ttk.Frame(params_frame)
        seed_frame.pack(fill="x", pady=5)
        ttk.Label(seed_frame, text="Seed (0 = random):", width=15).pack(side="left")
        seed_entry = ttk.Entry(seed_frame, textvariable=self.seed_var)
        seed_entry.pack(fill="x", expand=True, side="left", padx=5)

        # --- Config Submit ---
        btn_submit_config = ttk.Button(params_frame, text="Submit Config", command=self.on_submit_config)
        btn_submit_config.pack(pady=10)

    def add_slider(self, parent, label, variable, from_, to, is_int=False):
        row = ttk.Frame(parent)
        row.pack(fill="x", expand=True, pady=2)
        ttk.Label(row, text=label, width=12).pack(side="left")
        
        fmt = "%.0f" if is_int else "%.2f"
        
        slider = ttk.Scale(
            row,
            variable=variable,
            from_=from_,
            to=to,
            orient="horizontal",
            command=lambda v, var=variable, fmt=fmt: var.set(float(fmt % float(v)))
        )
        slider.pack(side="left", fill="x", expand=True, padx=5)
        
        val_label = ttk.Label(row, textvariable=variable, width=5)
        val_label.pack(side="right")
        variable.trace_add("write", lambda *args, v=variable, l=val_label, fmt=fmt: l.config(text=fmt % v.get()))
        val_label.config(text=fmt % variable.get()) 

    def on_prompt_scroll(self, event):
        """ Handles mouse wheel scrolling for prompt weight sliders. """
        widget = event.widget
        current_val = widget.get()
        # event.delta is for Windows/macOS, event.num is for Linux
        if event.delta > 0 or event.num == 4: # Scroll Up
            new_val = min(current_val + 0.1, 3.0) # 3.0 is slider max
        else: # Scroll Down
            new_val = max(current_val - 0.1, 0.0) # 0.0 is slider min
        
        widget.set(new_val)
        return "break" # Stop event from propagating

    def add_prompt_row(self, text="", weight=1.0):
        row_frame = ttk.Frame(self.prompt_rows_frame)
        row_frame.pack(fill="x", pady=2, padx=5)
        
        ttk.Label(row_frame, text="Prompt:").pack(side="left")
        prompt_entry = ttk.Entry(row_frame)
        prompt_entry.insert(0, text)
        prompt_entry.pack(side="left", fill="x", expand=True, padx=5)
        
        # --- New Weight Slider ---
        ttk.Label(row_frame, text="Weight:").pack(side="left")
        
        weight_var = tk.DoubleVar(value=weight)
        weight_slider = ttk.Scale(
            row_frame,
            variable=weight_var,
            from_=0.0,
            to=3.0, # Max weight of 3.0
            orient="horizontal"
        )
        weight_slider.pack(side="left", fill="x", expand=True, padx=5)
        
        weight_label = ttk.Label(row_frame, text="%.1f" % weight, width=4)
        weight_label.pack(side="left")
        
        # Update label on slider move
        weight_var.trace_add("write", lambda *args, v=weight_var, l=weight_label: l.config(text="%.1f" % v.get()))
        
        # Bind mouse wheel to slider
        weight_slider.bind("<MouseWheel>", self.on_prompt_scroll)
        weight_slider.bind("<Button-4>", self.on_prompt_scroll) # Linux
        weight_slider.bind("<Button-5>", self.on_prompt_scroll) # Linux

        # Store var in widget for easy retrieval
        row_frame.weight_var = weight_var 
        row_frame.prompt_entry = prompt_entry
        # --- End New Weight Slider ---
        
        remove_btn = ttk.Button(row_frame, text="X", width=2, command=row_frame.destroy)
        remove_btn.pack(side="right", padx=5)

        # --- Bind for Live Mode ---
        weight_var.trace_add("write", self.on_live_prompt_update)
        prompt_entry.bind("<KeyRelease>", self.on_live_prompt_update)
        
    def run_on_async_thread(self, coro):
        """Helper to safely run a coroutine on the async thread."""
        if self.session and self.async_loop:
            asyncio.run_coroutine_threadsafe(coro, self.async_loop)
        else:
            self.status_var.set("Not connected.")
            print("Cannot run coroutine: No session or loop.")

    # --- GUI Callbacks ---
    def on_play(self):
        print("Play button clicked")
        self.run_on_async_thread(self.session.play())

    def on_pause(self):
        print("Pause button clicked")
        self.run_on_async_thread(self.session.pause())
        
    def on_stop(self):
        print("Stop button clicked")
        self.run_on_async_thread(self.session.stop())

    def _get_prompts_from_gui(self):
        """Helper to read all prompts from the GUI."""
        prompts_list = []
        try:
            for row_frame in self.prompt_rows_frame.winfo_children():
                prompt_text = row_frame.prompt_entry.get()
                weight_val = row_frame.weight_var.get()
                
                if prompt_text:
                    prompts_list.append(
                        types.WeightedPrompt(text=prompt_text.strip(), weight=weight_val)
                    )
            return prompts_list
        except Exception as e:
            self.status_var.set(f"Error reading prompts: {e}")
            return None

    def on_submit_prompts(self):
        print("Submit Prompts button clicked")
        prompts_list = self._get_prompts_from_gui()
            
        if prompts_list:
            print(f"Setting prompts: {prompts_list}")
            self.run_on_async_thread(
                self.session.set_weighted_prompts(prompts=prompts_list)
            )
            self.status_var.set("Prompts updated!")
        elif prompts_list is not None:
            self.status_var.set("No valid prompts entered.")
    
    def _build_config_from_gui(self):
        """Helper to read all config vars and create a config object."""
        try:
            scale_str = self.scale_var.get()
            scale_enum = SCALE_MAP.get(scale_str, types.Scale.SCALE_UNSPECIFIED)
            mode_str = self.mode_var.get()
            mode_enum = MODE_MAP.get(mode_str, types.MusicGenerationMode.QUALITY)

            seed_str = self.seed_var.get()
            seed_int = None
            val = int(seed_str)
            if val > 0: seed_int = val
            
            return types.LiveMusicGenerationConfig(
                bpm=int(self.bpm_var.get()),
                guidance=self.guidance_var.get(),
                density=self.density_var.get(),
                brightness=self.brightness_var.get(),
                temperature=self.temp_var.get(),
                top_k=int(self.top_k_var.get()),
                scale=scale_enum,
                music_generation_mode=mode_enum,
                mute_bass=self.mute_bass_var.get(),
                mute_drums=self.mute_drums_var.get(),
                only_bass_and_drums=self.only_bass_drums_var.get(),
                seed=seed_int
            )
        except ValueError as e:
            self.status_var.set(f"Error: Invalid number in config. {e}")
            return None
        except Exception as e:
            self.status_var.set(f"Error building config: {e}")
            return None

    def on_submit_config(self):
        """
        Handles the 'Submit Config' button press.
        Decides whether to submit immediately or start a smooth update.
        """
        print("Submit Config button clicked")
        if self.smooth_mode_var.get() and not self.live_mode_var.get():
            self.start_smooth_config_update()
        else:
            self.submit_config_immediately()
            
    def submit_config_immediately(self):
        """Builds and sends the config to Lyria all at once."""
        print("Submitting config immediately...")
        if not self.current_config:
            self.status_var.set("Config not ready. Still connecting.")
            return
            
        new_config = self._build_config_from_gui()
        if not new_config:
            return # Error already set by helper

        # Check if a context reset is needed
        reset_needed = (self.current_config.bpm != new_config.bpm) or \
                       (self.current_config.scale != new_config.scale)
        
        self.current_config = new_config

        print(f"Setting new config: {self.current_config}")
        self.run_on_async_thread(
            self.session.set_music_generation_config(config=self.current_config)
        )
        
        if reset_needed:
            print("BPM or Scale changed, resetting context...")
            self.run_on_async_thread(self.session.reset_context())
            self.status_var.set("Config updated (BPM/Scale reset).")
        else:
            self.status_var.set("Config updated.")

    def start_smooth_config_update(self):
        """Spawns a new thread to handle the smooth interpolation."""
        print("Starting smooth config update...")
        if self.smooth_thread and self.smooth_thread.is_alive():
            self.status_var.set("Already smoothing. Please wait.")
            return
            
        start_config = self.current_config
        target_config = self._build_config_from_gui()
        if not target_config: return
        
        try:
            steps = int(self.smooth_steps_var.get())
            delay = float(self.smooth_delay_var.get())
        except ValueError:
            self.status_var.set("Error: Steps/Delay must be numbers.")
            return
            
        # BPM and Scale changes require a hard reset,
        # so we do them immediately and bypass smoothing.
        if (start_config.bpm != target_config.bpm) or \
           (start_config.scale != target_config.scale):
            self.status_var.set("BPM/Scale changed. Submitting immediately.")
            self.submit_config_immediately()
            return
            
        # Spawn the smoother thread
        self.smooth_thread = threading.Thread(
            target=self._smooth_config_worker,
            args=(start_config, target_config, steps, delay),
            daemon=True
        )
        self.smooth_thread.start()

    def _smooth_config_worker(self, start_config, target_config, steps, delay):
        """
        Runs in a separate thread to interpolate config values.
        Only interpolates float values.
        """
        self.status_var.set(f"Smoothing over {steps} steps...")
        
        # Get start and end values for parameters we can smooth
        smooth_params = {
            'guidance': (start_config.guidance, target_config.guidance),
            'density': (start_config.density, target_config.density),
            'brightness': (start_config.brightness, target_config.brightness),
            'temperature': (start_config.temperature, target_config.temperature),
            'top_k': (start_config.top_k, target_config.top_k)
        }
        
        for i in range(1, steps + 1):
            if not self.is_running: return # Exit if app is closing
            
            # Calculate interpolated values
            interp_config_vals = {}
            for key, (start, end) in smooth_params.items():
                interp_val = start + (end - start) * (i / steps)
                interp_config_vals[key] = interp_val

            # Build a new config object for this step
            # It inherits non-smoothed values (like bools, enums) from the target
            step_config = types.LiveMusicGenerationConfig(
                bpm=target_config.bpm,
                scale=target_config.scale,
                music_generation_mode=target_config.music_generation_mode,
                mute_bass=target_config.mute_bass,
                mute_drums=target_config.mute_drums,
                only_bass_and_drums=target_config.only_bass_and_drums,
                seed=target_config.seed,
                # Set interpolated values
                guidance=interp_config_vals['guidance'],
                density=interp_config_vals['density'],
                brightness=interp_config_vals['brightness'],
                temperature=interp_config_vals['temperature'],
                top_k=int(interp_config_vals['top_k']) # top_k must be int
            )
            
            # Send the step
            self.run_on_async_thread(
                self.session.set_music_generation_config(config=step_config)
            )
            
            # Update GUI status
            self.status_var.set(f"Smoothing step {i}/{steps}...")
            
            # Sleep for the delay
            time.sleep(delay)
            
        # Send the final target config to ensure precision
        self.run_on_async_thread(
            self.session.set_music_generation_config(config=target_config)
        )
        self.current_config = target_config
        self.status_var.set("Smoothing complete.")

    def on_live_config_update(self, *args):
        """Called by tracers on config variables."""
        if self.live_mode_var.get():
            # Stop any in-progress smooth update
            if self.smooth_thread and self.smooth_thread.is_alive():
                self.smooth_thread.join() # This is blocking, maybe not ideal...
                # A better way might be a 'cancel' event, but this is simpler.
            
            self.submit_config_immediately()
    
    def on_live_prompt_update(self, *args):
        """Called by tracers on prompt variables/entries."""
        if self.live_mode_var.get():
            self.on_submit_prompts()
            
    def bind_live_updates(self):
        """Binds all relevant variables to their live update handlers."""
        # Config variables
        config_vars = [
            self.scale_var, self.mode_var, self.bpm_var, self.guidance_var,
            self.density_var, self.brightness_var, self.temp_var, self.top_k_var,
            self.seed_var, self.mute_bass_var, self.mute_drums_var, 
            self.only_bass_drums_var
        ]
        for var in config_vars:
            var.trace_add("write", self.on_live_config_update)
        
        # Note: Prompt vars are bound in `add_prompt_row`

    def on_closing(self):
        print("Window is closing...")
        self.is_running = False 
        self.status_var.set("Shutting down...")
        
        if self.session:
            self.run_on_async_thread(self.session.stop())
            
        if self.quit_event:
            self.async_loop.call_soon_threadsafe(self.quit_event.set)
            
        if self.stream:
            self.stream.stop_stream()
            self.stream.close()
            
        if self.p:
            self.p.terminate()
            
        self.root.destroy()
        print("Cleanup complete.")

# --- Main execution ---
if __name__ == "__main__":
    if API_KEY == "YOUR_API_KEY":
        print("ERROR: Please update the API_KEY variable with your actual Gemini API key.")
        sys.exit(1)

    # --- Setup PyAudio ---
    p = pyaudio.PyAudio()
    stream = p.open(format=PYAUDIO_FORMAT,
                    channels=CHANNELS,
                    rate=RATE,
                    output=True,
                    frames_per_buffer=BUFFER_SIZE)
    stream.start_stream()
    print("PyAudio stream opened and started (48kHz, Stereo).")

    # --- Setup and run Tkinter ---
    root = tk.Tk()
    app = LyriaGUI(root, stream, p)
    
    try:
        root.mainloop()
    except KeyboardInterrupt:
        print("Caught interrupt. Closing.")
        app.on_closing()