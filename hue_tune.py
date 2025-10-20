import os
import cv2
import numpy as np
import pyaudio
import time
import threading
import tkinter as tk
from tkinter import ttk
from tkinter import filedialog
from PIL import Image, ImageTk

# --- Configurações de Áudio e Mapeamento ---
CHUNK = 1024
RATE = 44100
PENTATONIC_SCALE_FREQS = [261.63, 293.66, 329.63, 392.00, 440.00, 523.25]
HUE_SEGMENT_SIZE = 180 / len(PENTATONIC_SCALE_FREQS)
ROI_SIZE = 50

# --- Variáveis de Controle Globais ---
global is_running, ANALYSIS_MODE, image_path, stream, ROI_CENTER_X, ROI_CENTER_Y, current_banner_image
is_running = False
ANALYSIS_MODE = 'camera'
image_path = None
stream = None
ROI_CENTER_X = None
ROI_CENTER_Y = None
current_banner_image = None

# Inicialização do PyAudio
p = pyaudio.PyAudio()

# --- Funções de Mapeamento de Som ---
def get_frequency_from_hue(hue):
    hue = max(0, min(179, hue))
    segment_index = int(hue // HUE_SEGMENT_SIZE)
    segment_index = min(segment_index, len(PENTATONIC_SCALE_FREQS) - 1)
    return PENTATONIC_SCALE_FREQS[segment_index]

def map_value_saturation_to_volume(value, saturation):
    volume_by_value = np.interp(value, [0, 255], [0.0, 0.4])
    saturation_factor = np.interp(saturation, [0, 255], [0.0, 1.0])
    final_volume = volume_by_value * saturation_factor
    return min(final_volume, 0.5)

def generate_wave(frequency, volume, saturation_for_timbre, duration_chunk=CHUNK):
    t = np.arange(duration_chunk) / RATE
    sine_wave = np.sin(2 * np.pi * frequency * t)
    square_wave = np.sign(np.sin(2 * np.pi * frequency * t))
    mix_factor = np.interp(saturation_for_timbre, [0, 255], [0.0, 0.8])
    combined_wave = (1 - mix_factor) * sine_wave + mix_factor * square_wave
    wave = volume * combined_wave
    return wave.astype(np.float32).tobytes()

# --- Tratamento de Clique do Mouse (Apenas para Imagens) ---
def mouse_callback(event, x, y, flags, param):
    global ROI_CENTER_X, ROI_CENTER_Y
    if event == cv2.EVENT_LBUTTONDOWN:
        ROI_CENTER_X = x
        ROI_CENTER_Y = y

# --- Funções de Controle da GUI (Tkinter) ---
def update_gui_status(hue, volume):
    hue_label.config(text=f"Matiz (Hue): {hue:.0f}°")
    volume_label.config(text=f"Volume Atual: {volume:.2f}")

def update_status_label(status):
    status_label.config(text=f"Status: {status}")

def start_stop_synth():
    global is_running, ANALYSIS_MODE

    if not is_running:
        is_running = True

        if ANALYSIS_MODE == 'camera':
            root.after(0, update_status_label, "RODANDO: Câmera Ativa...")
            root.after(0, start_button.config, {'text': "Parar"})
        else:
            root.after(0, update_status_label, "RODANDO: Analisando Imagem...")
            root.after(0, start_button.config, {'text': "Parar"})

        thread = threading.Thread(target=color_to_sound_loop, daemon=True)
        thread.start()
    else:
        stop_synth()

def stop_synth():
    global is_running
    if is_running:
        is_running = False
        root.after(0, start_button.config, {'text': "Parando..."})
        root.after(0, update_status_label, "Parando (Aguarde a Limpeza...)")

def open_image_file():
    global ANALYSIS_MODE, image_path, ROI_CENTER_X, ROI_CENTER_Y

    filetypes = [
        ('Arquivos de Imagem', '*.jpg *.jpeg *.png *.bmp'),
        ('Todos os Arquivos', '*.*')
    ]

    path = filedialog.askopenfilename(title='Selecione uma Imagem para Análise', filetypes=filetypes)

    if path:
        image_path = path
        ANALYSIS_MODE = 'file'
        root.after(0, update_status_label, f"Arquivo Carregado: {os.path.basename(image_path)}")
        root.after(0, start_button.config, {'text': "Analisar Imagem"})

        ROI_CENTER_X = None
        ROI_CENTER_Y = None

        if is_running:
            stop_synth()
            root.after(500, start_stop_synth)
    else:
        if image_path is None or ANALYSIS_MODE == 'camera':
            ANALYSIS_MODE = 'camera'
            root.after(0, start_button.config, {'text': "Iniciar Câmera"})
            root.after(0, update_status_label, "Aguardando Início (Modo Câmera)")

# --- Função Principal de Processamento UNIFICADA ---
def color_to_sound_loop():
    global is_running, stream, ANALYSIS_MODE, image_path, ROI_CENTER_X, ROI_CENTER_Y

    cap = None
    window_title = ''

    try:
        if ANALYSIS_MODE == 'camera':
            cap = cv2.VideoCapture(0)
            if not cap.isOpened():
                print("Erro: Câmera não detectada ou em uso.")
                is_running = False
                root.after(0, update_status_label, "Erro: Câmera não detectada.")
                return
            frame_source = cap
            window_title = 'Camera Feed (Foque a Cor no Quadrado Branco)'
            frame_width = int(frame_source.get(cv2.CAP_PROP_FRAME_WIDTH))
            frame_height = int(frame_source.get(cv2.CAP_PROP_FRAME_HEIGHT))

        elif ANALYSIS_MODE == 'file':
            if not image_path:
                is_running = False
                return

            img = cv2.imread(image_path)
            if img is None:
                print(f"Erro ao ler a imagem: {image_path}")
                is_running = False
                root.after(0, update_status_label, "Erro ao ler a imagem.")
                return

            frame_source = [img]
            window_title = f'Análise de Imagem: {os.path.basename(image_path)}'
            frame_height, frame_width, _ = frame_source[0].shape

            cv2.namedWindow(window_title)
            cv2.setMouseCallback(window_title, mouse_callback)

        if ROI_CENTER_X is None or ROI_CENTER_Y is None:
            ROI_CENTER_X = frame_width // 2
            ROI_CENTER_Y = frame_height // 2

        # Abre stream de áudio
        try:
            stream = p.open(format=pyaudio.paFloat32, channels=1, rate=RATE, output=True, frames_per_buffer=CHUNK)
        except Exception as e:
            print("Erro ao abrir stream de áudio:", e)
            root.after(0, update_status_label, "Erro no Áudio.")
            is_running = False
            return

        while is_running:
            if ANALYSIS_MODE == 'camera':
                ret, frame = frame_source.read()
                if not ret:
                    print("Falha ao capturar frame da câmera.")
                    break
            else:  # file
                frame = frame_source[0].copy()
                # breve pausa para não sobrecarregar a CPU
                time.sleep(0.01)

            start_x = int(ROI_CENTER_X - ROI_SIZE // 2)
            end_x = int(ROI_CENTER_X + ROI_SIZE // 2)
            start_y = int(ROI_CENTER_Y - ROI_SIZE // 2)
            end_y = int(ROI_CENTER_Y + ROI_SIZE // 2)

            # Garantir índices válidos
            start_x = int(np.clip(start_x, 0, frame_width - 1))
            end_x = int(np.clip(end_x, 1, frame_width))
            start_y = int(np.clip(start_y, 0, frame_height - 1))
            end_y = int(np.clip(end_y, 1, frame_height))

            # Proteção caso ROI seja inválida
            if end_x <= start_x or end_y <= start_y:
                roi = None
            else:
                roi = frame[start_y:end_y, start_x:end_x]

            if roi is None or roi.size == 0:
                hue = 0.0
                saturation = 0.0
                value = 0.0
            else:
                try:
                    hsv_roi = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
                    avg_hsv = cv2.mean(hsv_roi)[:3]
                    hue, saturation, value = avg_hsv
                except Exception as e:
                    print("Erro processando ROI:", e)
                    hue = saturation = value = 0.0

            frequency = get_frequency_from_hue(hue)
            volume = map_value_saturation_to_volume(value, saturation)

            if volume > 0.005:
                audio_data = generate_wave(frequency, volume, saturation)
                try:
                    stream.write(audio_data)
                except Exception:
                    # se stream falhar, tente escrever zeros
                    stream.write(np.zeros(CHUNK, dtype=np.float32).tobytes())
            else:
                # silêncio
                stream.write(np.zeros(CHUNK, dtype=np.float32).tobytes())

            cv2.rectangle(frame, (start_x, start_y), (end_x, end_y), (255, 255, 255), 2)
            text = f"H:{hue:.0f} V:{value:.0f} | Freq:{frequency:.1f} Vol:{volume:.2f}"
            cv2.putText(frame, text, (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)
            cv2.imshow(window_title, frame)

            # Atualiza GUI de forma segura (thread principal)
            root.after(0, update_gui_status, hue, volume)

            if cv2.waitKey(1) & 0xFF == ord('q'):
                break

            # Se a janela foi fechada manualmente
            try:
                if cv2.getWindowProperty(window_title, cv2.WND_PROP_VISIBLE) < 1:
                    break
            except Exception:
                # Em algumas plataformas pode lançar se a janela não existir
                break

    finally:
        # Limpeza
        if cap and cap.isOpened():
            cap.release()

        if stream:
            try:
                if stream.is_active():
                    stream.stop_stream()
            except Exception:
                pass
            try:
                stream.close()
            except Exception:
                pass
            stream = None

        try:
            cv2.destroyAllWindows()
        except Exception:
            pass

        # Atualizações finais na GUI (usando root.after para thread-safe)
        if image_path and ANALYSIS_MODE == 'file':
            root.after(0, start_button.config, {'text': "Analisar Imagem"})
            root.after(0, update_status_label, f"Parado. Imagem: {os.path.basename(image_path)}")
        else:
            ANALYSIS_MODE = 'camera'
            root.after(0, start_button.config, {'text': "Iniciar Câmera"})
            root.after(0, update_status_label, "Parado. Modo Câmera.")

        # Reset ROI (será recalculado ao iniciar novamente)
        ROI_CENTER_X = None
        ROI_CENTER_Y = None

# --- Banner ---
def load_banner_image(file_path):
    global current_banner_image
    try:
        img = Image.open(file_path)
        img = img.resize((360, 150), Image.Resampling.LANCZOS)
        current_banner_image = ImageTk.PhotoImage(img)
        return current_banner_image
    except FileNotFoundError:
        print(f"Erro: Imagem do banner não encontrada em {file_path}")
        return None
    except Exception as e:
        print(f"Erro ao carregar ou redimensionar banner: {e}")
        return None

# --- GUI ---
root = tk.Tk()
root.title("HueTune - Sintetizador de Cores")
root.geometry("400x350")
root.resizable(False, False)

banner_frame = ttk.Frame(root)
banner_frame.pack(pady=10)

# ajuste o caminho para sua imagem de banner existente
banner_image = load_banner_image(r"C:\Users\dearm\OneDrive\Desktop\SOMCORES\Gemini_Generated_Image_765ki765ki765ki7.png")
banner_label = ttk.Label(banner_frame, image=banner_image)
banner_label.pack()

bottom_frame = ttk.Frame(root, padding="10 10 10 10")
bottom_frame.pack(fill=tk.X, expand=True)

start_button = ttk.Button(bottom_frame, text="Iniciar Câmera", command=start_stop_synth)
start_button.grid(row=0, column=0, pady=5, padx=5, sticky=tk.W+tk.E)

image_button = ttk.Button(bottom_frame, text="Carregar Imagem", command=open_image_file)
image_button.grid(row=0, column=1, pady=5, padx=5, sticky=tk.W+tk.E)

status_label = ttk.Label(bottom_frame, text="Status: Aguardando Início", font=('Arial', 10, 'bold'))
status_label.grid(row=1, column=0, columnspan=2, pady=5)

hue_label = ttk.Label(bottom_frame, text="Matiz (Hue): --")
hue_label.grid(row=2, column=0, sticky=tk.W, pady=2, columnspan=2)

volume_label = ttk.Label(bottom_frame, text="Volume Atual: --")
volume_label.grid(row=3, column=0, sticky=tk.W, pady=2, columnspan=2)

ttk.Label(bottom_frame, text="Dica: No modo Imagem, clique para mudar o som!", foreground="gray").grid(row=4, column=0, columnspan=2, pady=5)

bottom_frame.grid_columnconfigure(0, weight=1)
bottom_frame.grid_columnconfigure(1, weight=1)

def on_closing():
    global is_running
    if is_running:
        stop_synth()
        root.after(500, root.destroy)
    else:
        root.destroy()

root.protocol("WM_DELETE_WINDOW", on_closing)
root.after(0, update_status_label, "Aguardando Início")

try:
    root.mainloop()
finally:
    # final cleanup
    try:
        if stream:
            if stream.is_active():
                stream.stop_stream()
            stream.close()
    except Exception:
        pass
    try:
        p.terminate()
    except Exception:
        pass
