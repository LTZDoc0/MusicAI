# =============================================================================
#  musica_ia.py - Generatore di musica IA con ACE-Step 1.5
#  Versione 1.4 - LTZ
#  Un solo sorgente per Windows e Linux.
#  (versione commentata: il codice è identico a quello in uso, cambiano solo i commenti)
# =============================================================================
#
#  COSA FA
#  Genera brani musicali, anche con voce cantata, a partire da una descrizione dello
#  stile e da un testo. Il lavoro vero lo fa ACE-Step 1.5, un modello open source
#  (ACE Studio e StepFun). Questo programma è l'interfaccia: scarica i modelli,
#  li carica nella scheda video, passa i parametri ad ACE-Step, salva i brani e
#  mostra tutto quello che succede, con dati misurati.
#
#  COME È ORGANIZZATO (dall'alto verso il basso)
#   1. Avvio: trova la cartella ACE-Step-1.5, controlla l'interprete Python o, se
#      gira come eseguibile, prepara i percorsi delle librerie esterne.
#   2. Costanti: repository dei modelli, lingue, metriche, note.
#   3. Funzioni di servizio: formattazione, memoria (Windows: RAM + file di paging;
#      Linux: RAM + swap), driver NVIDIA, voce di menu su Linux, scrittura WAV 16 bit.
#   4. Classe Motore: lavora in un thread separato. Verifica e scarica i modelli,
#      li carica a fasi, genera la musica. Comunica con la finestra SOLO tramite
#      segnali Qt (messaggio, progresso, fase, caricato, generato).
#   5. Classe Finestra: l'interfaccia Qt. Raccoglie i parametri, li manda al Motore
#      con i segnali richiesta_carica e richiesta_genera, mostra registro, barra,
#      memoria, tabella dei brani e lettore audio.
#   6. main(): crea l'applicazione Qt e la finestra.
#
#  PERCHÉ DUE THREAD
#  Caricare i modelli e generare richiede da secondi a minuti. Se lo facesse il
#  thread dell'interfaccia, la finestra resterebbe bloccata ("non risponde").
#  Il Motore vive quindi in un QThread proprio; i segnali Qt passano i dati tra i
#  due thread in modo sicuro (connessione "in coda").
#
#  DOVE STANNO I FILE - WINDOWS
#   Script di sviluppo:   C:\Musica\musica_ia.py   (Thonny, interprete di ACE-Step)
#   Prodotto portabile:   C:\Musica\MusicaIA\  ->  MusicaIA.exe, _internal\,
#                         ACE-Step-1.5\ (Python, librerie, modelli), Brani\
#   Interprete per Thonny:
#    C:\Musica\MusicaIA\ACE-Step-1.5\python_embeded\python.exe
#   L'eseguibile si costruisce con costruisci_exe.py (PyInstaller).
#
#  DOVE STANNO I FILE - LINUX (Mint 22 e derivate di Debian/Ubuntu)
#   Prodotto portabile:   MusicaIA/  ->  MusicaIA (lanciatore), musica_ia.pyc (bytecode),
#                         ACE-Step-1.5/ (python/ portatile, librerie, modelli), Brani/
#   Il lanciatore esegue musica_ia.pyc con MusicaIA/ACE-Step-1.5/python/bin/python3.
#   Tutto si costruisce con costruisci_linux.py e si comprime con comprimi_linux.py.
# =============================================================================


# Librerie standard di Python: disponibili sempre, sia nello script sia nell'eseguibile.
import os
import sys
import time
import ctypes
import shutil
import hashlib
import datetime
import platform
import threading
import traceback
import subprocess

# PyInstaller imposta sys.frozen = True dentro l'eseguibile: così il programma sa
# se sta girando come script (Thonny) o come MusicaIA.exe, e si comporta di conseguenza.
ESEGUIBILE = bool(getattr(sys, "frozen", False))
WINDOWS = sys.platform == "win32"


def _cartella_base():
    """Cartella del prodotto, quella che contiene ACE-Step-1.5.

    Eseguibile: è la cartella dell'eseguibile (MusicaIA), che contiene tutto ed è portabile.
    Script di sviluppo in C:\\Musica: è la sottocartella MusicaIA, così script ed eseguibile
    usano la stessa copia di Python, librerie e modelli."""
    if ESEGUIBILE:
        partenza = os.path.dirname(os.path.abspath(sys.executable))
    else:
        partenza = os.path.dirname(os.path.abspath(__file__))
    for candidata in (partenza, os.path.join(partenza, "MusicaIA"), os.path.dirname(partenza)):
        if os.path.isdir(os.path.join(candidata, "ACE-Step-1.5")):
            return candidata
    return partenza


# Tutti i percorsi del programma derivano da qui: nessun percorso assoluto scritto
# nel codice, quindi la cartella del prodotto si può spostare su qualunque disco.
CARTELLA_PROGRAMMA = _cartella_base()
CARTELLA_ACESTEP = os.path.join(CARTELLA_PROGRAMMA, "ACE-Step-1.5")
CARTELLA_MODELLI = os.path.join(CARTELLA_ACESTEP, "checkpoints")
CARTELLA_BRANI = os.path.join(CARTELLA_PROGRAMMA, "Brani")

# Il Python portatile con PyTorch, CUDA 12.8 e tutte le librerie (versione 3.11).
# Windows: il Python "embeddable" del pacchetto di ACE-Step, con PyTorch 2.7.1. Il nome
#   "embeded" con una sola d è quello scelto da chi ha preparato il pacchetto: va lasciato così.
# Linux: python-build-standalone, con PyTorch 2.10, preparato da costruisci_linux.py.
CARTELLA_PYTHON = os.path.join(CARTELLA_ACESTEP, "python_embeded" if WINDOWS else "python")
PYTHON_CORRETTO = os.path.join(CARTELLA_PYTHON, "python.exe" if WINDOWS else os.path.join("bin", "python3"))


# Errori PRIMA che esista la finestra Qt (per esempio una libreria che non si carica):
# non c'è ancora il registro, quindi si usa una finestra di messaggio del sistema
# (Windows: MessageBoxW via ctypes; Linux: zenity) e si scrive lo stesso testo in
# errore_avvio.txt.
def _errore_avvio(testo):
    """Errore prima che Qt sia disponibile: finestra di sistema e file di testo."""
    try:
        with open(os.path.join(CARTELLA_PROGRAMMA, "errore_avvio.txt"), "w", encoding="utf-8") as f:
            f.write(testo)
    except Exception:
        pass
    print(testo)
    titolo = "Generatore di musica IA - errore di avvio"
    if WINDOWS:
        try:
            ctypes.windll.user32.MessageBoxW(None, testo[-3000:], titolo, 0x10)
        except Exception:
            pass
    else:
        # zenity è presente in Linux Mint; se manca resta il file errore_avvio.txt
        try:
            subprocess.run(["zenity", "--error", "--no-markup", "--width=900", "--title", titolo,
                            "--text", testo[-3000:]], timeout=3600)
        except Exception:
            pass
    raise SystemExit(1)


# Solo per MusicaIA.exe (Windows; su Linux non si usa PyInstaller). L'eseguibile contiene il nostro codice e la libreria standard,
# ma NON PyTorch, Qt, ACE-Step e le altre librerie: queste vengono prese dalla cartella
# ACE-Step-1.5, aggiungendo i percorsi giusti a sys.path. Funziona solo se l'eseguibile
# è stato costruito con lo stesso Python 3.11 del pacchetto (stessa ABI dei file .pyd).
def _prepara_eseguibile():
    """Nell'eseguibile: usa la libreria standard, le librerie e le DLL del Python di ACE-Step."""
    if sys.version_info[:2] != (3, 11):
        _errore_avvio(f"L'eseguibile è stato costruito con Python {sys.version.split()[0]}, "
                      "ma le librerie di ACE-Step richiedono Python 3.11.")
    if not os.path.isdir(CARTELLA_PYTHON):
        _errore_avvio(f"Non trovo il Python di ACE-Step in:\n{CARTELLA_PYTHON}\n\n"
                      "La cartella ACE-Step-1.5 deve stare nella stessa cartella dell'eseguibile.")
    # La compilazione di PyTorch non deve avviare processi figli: nell'eseguibile
    # sys.executable è il programma stesso, non un interprete Python
    os.environ.setdefault("TORCHINDUCTOR_COMPILE_THREADS", "1")
    # Triton (usato dalla compilazione di PyTorch) cerca le intestazioni e le librerie di Python
    # (cartelle Include e libs) a partire da sys.prefix: le faccio puntare al Python di ACE-Step
    sys.prefix = sys.exec_prefix = sys.base_prefix = sys.base_exec_prefix = CARTELLA_PYTHON
    sito = os.path.join(CARTELLA_PYTHON, "Lib", "site-packages")
    for percorso in (os.path.join(CARTELLA_PYTHON, "python311.zip"), CARTELLA_PYTHON, sito):
        if percorso not in sys.path:
            sys.path.append(percorso)
    # File .pth di site-packages: aggiungo solo le righe che sono percorsi
    for nome in sorted(os.listdir(sito)):
        if not nome.endswith(".pth"):
            continue
        with open(os.path.join(sito, nome), encoding="utf-8", errors="replace") as f:
            for riga in f:
                riga = riga.strip()
                if not riga or riga.startswith(("#", "import ")):
                    continue
                percorso = riga if os.path.isabs(riga) else os.path.join(sito, riga)
                if os.path.isdir(percorso) and percorso not in sys.path:
                    sys.path.append(percorso)
    try:
        os.add_dll_directory(CARTELLA_PYTHON)
    except Exception:
        pass


# Solo per lo script (e su Linux per musica_ia.pyc): se si usa un altro Python (per
# esempio quello di sistema), le librerie di ACE-Step non sono compatibili.
# Windows: confronto la cartella di python.exe. Linux: l'eseguibile sta in python/bin,
# quindi confronto la cartella di installazione (sys.prefix). Meglio
# fermarsi subito con un messaggio chiaro che arrivare a un errore oscuro più avanti.
def _controlla_interprete():
    """Il programma funziona solo con il Python del pacchetto di ACE-Step."""
    if WINDOWS:
        attuale = os.path.normcase(os.path.dirname(os.path.abspath(sys.executable)))
        if attuale == os.path.normcase(CARTELLA_PYTHON):
            return
    else:
        # Su Linux l'eseguibile sta in python/bin: confronto la cartella di installazione
        if os.path.realpath(sys.prefix) == os.path.realpath(CARTELLA_PYTHON):
            return
    testo = ("Interprete Python sbagliato.\n\n"
             f"In uso:   {sys.executable}  (Python {sys.version.split()[0]})\n"
             f"Corretto: {PYTHON_CORRETTO}\n\n"
             "In Thonny: Strumenti > Opzioni... > scheda Interprete > campo 'Eseguibile Python'.")
    print(testo)
    try:
        from PySide6.QtWidgets import QApplication, QMessageBox
        app = QApplication.instance() or QApplication(sys.argv)
        QMessageBox.critical(None, "Generatore di musica IA", testo)
    except Exception:
        pass
    raise SystemExit(1)


# Punto di avvio vero e proprio: queste righe vengono eseguite appena il file
# viene caricato, prima di importare le librerie pesanti.
if ESEGUIBILE:
    _prepara_eseguibile()
else:
    _controlla_interprete()

# La cartella ACE-Step-1.5 contiene il pacchetto Python "acestep": la aggiungo al
# percorso di ricerca dei moduli, così "import acestep..." funziona.
if CARTELLA_ACESTEP not in sys.path:
    sys.path.insert(0, CARTELLA_ACESTEP)

# types serve per sostituire un metodo di ACE-Step (vedi decodificatore in float32);
# multiprocessing per freeze_support(), richiesto dagli eseguibili PyInstaller su Windows.
import types
import multiprocessing

try:
    # Librerie pesanti. Se una manca o non è compatibile, l'errore completo finisce
    # in _errore_avvio() invece di far chiudere il programma senza spiegazioni.
    #  numpy, soundfile ...... calcoli sui campioni audio, lettura e scrittura WAV/MP3
    #  psutil ................ memoria RAM in uso
    #  requests .............. download dei modelli da Hugging Face
    #  sounddevice ........... riproduzione audio (PortAudio)
    #  torch ................. PyTorch: scheda video, memoria video
    #  PySide6 ............... Qt: tutta l'interfaccia grafica
    import numpy
    import psutil
    import requests
    import soundfile
    import sounddevice
    import torch

    from PySide6.QtCore import Qt, QObject, QThread, QTimer, QUrl, Signal, Slot
    from PySide6.QtGui import QFont, QFontDatabase, QAction, QDesktopServices
    from PySide6.QtWidgets import (
        QApplication, QMainWindow, QWidget, QLabel, QPushButton, QComboBox, QSpinBox,
        QPlainTextEdit, QCheckBox, QGroupBox, QGridLayout, QHBoxLayout, QVBoxLayout,
        QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView, QProgressBar,
        QSlider, QFileDialog, QMessageBox
    )
except Exception:
    _dettaglio = traceback.format_exc()
    _suggerimento = ""
    if not WINDOWS and "PortAudio" in _dettaglio:
        _suggerimento = ("Manca la libreria di sistema PortAudio, che serve per ascoltare i brani.\n"
                         "Rimedio: installare il pacchetto libportaudio2.\n\n")
    _errore_avvio("Caricamento delle librerie non riuscito.\n\n" + _suggerimento +
                  f"Cartella di ACE-Step: {CARTELLA_ACESTEP}\n\n" + _dettaglio)

# =============================================================================
#  COSTANTI
# =============================================================================
VERSIONE = "1.4"

# Repository Hugging Face
# Repository Hugging Face da cui si scaricano i modelli.
# Il repository principale contiene: decodificatore audio (vae), codificatore del testo
# (Qwen3-Embedding-0.6B), modello Turbo e modello linguistico 1,7B. Il programma
# scarica solo le cartelle che servono (CARTELLE_PRINCIPALI più il modello scelto).
REPO_PRINCIPALE = "ACE-Step/Ace-Step1.5"          # VAE, codificatore del testo, modello Turbo
CARTELLE_PRINCIPALI = ("vae/", "Qwen3-Embedding-0.6B/")
# Modelli linguistici: repository e sottocartella (il 1,7B sta dentro il repository principale)
# Il modello linguistico (LM) lo sceglie ACE-Step in base alla memoria video:
# 0,6B per le schede da 8 GB come la 3070 Ti, 1,7B o 4B per schede più grandi.
REPO_LM = {
    "acestep-5Hz-lm-0.6B": ("ACE-Step/acestep-5Hz-lm-0.6B", ""),
    "acestep-5Hz-lm-1.7B": (REPO_PRINCIPALE, "acestep-5Hz-lm-1.7B/"),
    "acestep-5Hz-lm-4B": ("ACE-Step/acestep-5Hz-lm-4B", ""),
}

# Modelli DiT: nome della cartella, descrizione, repository
# I tre modelli musicali (DiT): stessa dimensione (~4,8 GB), addestramento diverso.
#  Turbo ... distillato, 8 passi, veloce
#  SFT ..... rifinito per la qualità, 50 passi
#  Base .... modello di partenza, il più versatile (estrazione tracce, lego, completamento)
MODELLI = [
    ("acestep-v15-turbo", "Turbo (veloce, 8 passi)", REPO_PRINCIPALE),
    ("acestep-v15-sft", "SFT (lento, qualità migliore)", "ACE-Step/acestep-v15-sft"),
    ("acestep-v15-base", "Base (lento, più vario)", "ACE-Step/acestep-v15-base"),
]

# Parametri del download e del controllo di memoria.
# Hugging Face limita ogni singola connessione a circa 2,2 MB/s: con 16 connessioni
# parallele su intervalli di byte diversi dello stesso file la velocità si moltiplica.
CONNESSIONI = 16                 # connessioni parallele per i file grandi
SOGLIA_PARALLELO = 32 * 1024**2  # sotto questa dimensione: una sola connessione
MARGINE_RUNTIME = 3.0 * 1024**3  # memoria impegnata stimata per PyTorch e CUDA

# Lingua della voce: codice ISO passato ad ACE-Step, nome mostrato nella finestra.
# "unknown" = lascia decidere al modello linguistico (se attivo).
LINGUE = [
    ("unknown", "Automatica"), ("it", "Italiano"), ("en", "Inglese"), ("es", "Spagnolo"),
    ("fr", "Francese"), ("de", "Tedesco"), ("pt", "Portoghese"), ("ru", "Russo"),
    ("ja", "Giapponese"), ("ko", "Coreano"), ("zh", "Cinese"),
]

# Metrica: ACE-Step accetta solo 2, 3, 4 (quarti) e 6 (ottavi). "" = automatica.
METRICHE = [("", "Automatica"), ("2", "2/4"), ("3", "3/4"), ("4", "4/4"), ("6", "6/8")]
TESTO_METRICA = {"2": "2/4", "3": "3/4", "4": "4/4", "6": "6/8"}

# Nomi delle note: ACE-Step usa la notazione inglese ("C# minor"),
# la finestra mostra quella italiana ("Do# minore").
NOTE = [("C", "Do"), ("C#", "Do#"), ("D", "Re"), ("D#", "Re#"), ("E", "Mi"), ("F", "Fa"),
        ("F#", "Fa#"), ("G", "Sol"), ("G#", "Sol#"), ("A", "La"), ("A#", "La#"), ("B", "Si")]


# ---------------------------------------------------------------------------
# Funzioni di servizio
# ---------------------------------------------------------------------------
# =============================================================================
#  FUNZIONI DI SERVIZIO
# =============================================================================
def testo_tonalita(chiave):
    """Converte 'C# minor' in 'Do# minore'."""
    if not chiave:
        return ""
    parti = chiave.split()
    if len(parti) != 2:
        return chiave
    nomi = dict(NOTE)
    modo = "maggiore" if parti[1].lower() == "major" else "minore"
    return f"{nomi.get(parti[0], parti[0])} {modo}"


def formato_secondi(secondi):
    secondi = int(round(max(0, secondi)))
    return f"{secondi // 60}:{secondi % 60:02d}"


def gb(byte):
    return f"{byte / 1024**3:.2f} GB"


def mb(byte):
    return f"{byte / 1024**2:.1f} MB"


# Alcuni messaggi di ACE-Step contengono emoji scritte in UTF-8 ma lette come
# Windows-1252: compaiono come "âŒ". Questa funzione ricostruisce i byte originali
# e li rilegge correttamente in UTF-8. Se non ci riesce, restituisce il testo com'è.
def ripara_testo(testo):
    """Ripara il testo UTF-8 letto come cp1252 (es. 'âŒ' al posto di un simbolo)."""
    if "â" not in testo and "Ã" not in testo:
        return testo
    try:
        dati = bytearray()
        for c in testo:
            if ord(c) < 256:
                dati.append(ord(c))
            else:
                dati.extend(c.encode("cp1252"))
        return dati.decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return testo


# Conversione da float32 a PCM 16 bit con dither TPDF.
#  - Il tensore di ACE-Step è [canali, campioni] in float, fondo scala ±1.
#  - Dither TPDF = differenza di due rumori uniformi: distribuzione triangolare ±1 LSB.
#    Rende l'errore di quantizzazione un rumore bianco (circa -96 dBFS) scorrelato
#    dal segnale, invece di una distorsione legata al segnale stesso.
#  - Restituisce il picco (per il registro) e quanti campioni sono stati tagliati.
#  Misura di verifica fatta su un sinusoide: errore totale -96,3 dBFS, il valore teorico.
def scrivi_pcm16(percorso, tensore, sr):
    """Scrive l'audio float32 [canali, campioni] in WAV PCM 16 bit con dither TPDF (±1 LSB)."""
    dati = tensore.detach().float().cpu().numpy().T.astype(numpy.float64)   # [campioni, canali]
    generatore = numpy.random.default_rng()
    dither = generatore.random(dati.shape) - generatore.random(dati.shape)  # triangolare, ±1 LSB
    interi = numpy.round(dati * 32767.0 + dither)
    tagliati = int(numpy.count_nonzero((interi > 32767) | (interi < -32768)))
    interi = numpy.clip(interi, -32768, 32767).astype(numpy.int16)
    soundfile.write(percorso, interi, sr, subtype="PCM_16")
    picco = float(numpy.abs(dati).max()) if dati.size else 0.0
    return picco, tagliati


# MEMORIA DISPONIBILE PER IL PROGRAMMA
# Windows: struttura per GlobalMemoryStatusEx (kernel32).
#  ullTotalPageFile / ullAvailPageFile = memoria IMPEGNABILE (RAM + file di paging):
#  è il limite che, superato, produce l'errore 1455 "file di paging troppo piccolo".
class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]


# Linux: /proc/meminfo dà i valori in kB; li converto in byte.
def _meminfo_linux():
    """Valori di /proc/meminfo in byte."""
    valori = {}
    with open("/proc/meminfo", encoding="ascii") as f:
        for riga in f:
            nome, _, resto = riga.partition(":")
            parti = resto.split()
            if parti:
                valori[nome] = int(parti[0]) * (1024 if len(parti) > 1 else 1)
    return valori


def memoria_impegnabile():
    """Restituisce (limite, disponibile) della memoria che il programma può occupare.

    Windows: memoria impegnabile (RAM + file di paging), GlobalMemoryStatusEx.
    Linux: RAM + swap; disponibile = MemAvailable + SwapFree. Con l'impostazione normale
    del kernel (overcommit 0) il limite CommitLimit non viene applicato, quindi il dato
    che conta è la memoria realmente utilizzabile."""
    try:
        if WINDOWS:
            stato = _MEMORYSTATUSEX()
            stato.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stato))
            return stato.ullTotalPageFile, stato.ullAvailPageFile
        m = _meminfo_linux()
        return (m.get("MemTotal", 0) + m.get("SwapTotal", 0),
                m.get("MemAvailable", 0) + m.get("SwapFree", 0))
    except Exception:
        return 0, 0


# Nome della memoria controllata, usato nel registro e nei messaggi di errore
NOME_MEMORIA = "memoria impegnabile (RAM + file di paging)" if WINDOWS else "RAM + swap"


# Una riga con VRAM (da PyTorch), RAM in uso (da psutil) e memoria impegnata (Windows)
# oppure RAM + swap (Linux).
# È la riga mostrata in fondo alla finestra e ripetuta nel registro prima e dopo ogni fase.
def stato_memoria():
    """Riga di testo con VRAM, RAM in uso e memoria impegnata (Windows) o RAM + swap (Linux)."""
    try:
        libera, totale = torch.cuda.mem_get_info()
        vram = f"VRAM {gb(totale - libera)} / {gb(totale)}"
    except Exception:
        vram = "VRAM n.d."
    ram = psutil.virtual_memory()
    limite, disponibile = memoria_impegnabile()
    etichetta = "Impegnata" if WINDOWS else "RAM + swap in uso"
    impegnata = f"{etichetta} {gb(limite - disponibile)} / {gb(limite)}" if limite else f"{etichetta} n.d."
    return f"{vram} | RAM in uso {gb(ram.used)} / {gb(ram.total)} | {impegnata}"


# Versione del driver NVIDIA, scritta nel registro all'avvio. Su Windows CREATE_NO_WINDOW
# evita che si apra per un attimo una finestra di console.
def driver_nvidia():
    """Versione del driver NVIDIA letta con nvidia-smi (stringa vuota se non disponibile)."""
    try:
        opzioni = {"creationflags": 0x08000000} if WINDOWS else {}   # CREATE_NO_WINDOW
        r = subprocess.run(["nvidia-smi", "--query-gpu=driver_version", "--format=csv,noheader"],
                           capture_output=True, text=True, timeout=10, **opzioni)
        return r.stdout.strip().splitlines()[0] if r.returncode == 0 and r.stdout.strip() else ""
    except Exception:
        return ""


# Solo Linux: la voce "Generatore di musica IA" nel menu di Mint (Audio e video).
def voce_menu_linux():
    """Linux: crea o aggiorna la voce del programma nel menu (~/.local/share/applications).

    Il percorso del lanciatore va scritto per intero nella voce di menu: la aggiorno a ogni
    avvio, così resta giusta anche se la cartella MusicaIA viene spostata.
    Restituisce il testo da scrivere nel registro (vuoto se non c'è niente da fare)."""
    lanciatore = os.path.join(CARTELLA_PROGRAMMA, "MusicaIA")
    if WINDOWS or not os.path.isfile(lanciatore):
        return ""
    cartella = os.path.join(os.path.expanduser("~"), ".local", "share", "applications")
    file_voce = os.path.join(cartella, "musica-ia.desktop")
    icona = os.path.join(CARTELLA_PROGRAMMA, "icona.png")
    contenuto = ("[Desktop Entry]\n"
                 "Type=Application\n"
                 "Name=Generatore di musica IA\n"
                 "Comment=Musica con voce da prompt con ACE-Step 1.5 - LTZ\n"
                 f"Exec=\"{lanciatore}\"\n"
                 f"Path={CARTELLA_PROGRAMMA}\n"
                 f"Icon={icona if os.path.isfile(icona) else 'audio-x-generic'}\n"
                 "Terminal=false\n"
                 "Categories=AudioVideo;Audio;\n")
    try:
        if os.path.isfile(file_voce):
            with open(file_voce, encoding="utf-8") as f:
                if f.read() == contenuto:
                    return ""
        os.makedirs(cartella, exist_ok=True)
        with open(file_voce, "w", encoding="utf-8") as f:
            f.write(contenuto)
        return f"Voce di menu aggiornata: {file_voce} (punta a {lanciatore})"
    except Exception as e:
        return f"ATTENZIONE: voce di menu non scritta ({e})"


# ---------------------------------------------------------------------------
# Motore: verifica e scarica i modelli, li carica e genera la musica.
# Lavora in un thread separato, così la finestra resta reattiva.
# ---------------------------------------------------------------------------
# =============================================================================
#  MOTORE
#  Vive nel thread di lavoro. Ogni metodo marcato @Slot viene chiamato dalla finestra
#  tramite un segnale e gira in questo thread, non in quello dell'interfaccia.
#  Segnali verso la finestra:
#   messaggio(str) ............. una riga per il registro
#   progresso(int, str) ........ avanzamento in millesimi (0-1000) e testo di stato
#   fase(str) .................. inizio di una fase di durata sconosciuta ("" = finita);
#                                la finestra mostra da quanti secondi è in corso
#   caricato(bool, str, dict) .. fine caricamento: riuscito?, errore, informazioni
#   generato(bool, str, list) .. fine generazione: riuscita?, messaggio, brani salvati
# =============================================================================
class Motore(QObject):
    messaggio = Signal(str)
    progresso = Signal(int, str)          # permille (0-1000) e testo di stato
    fase = Signal(str)                    # inizio di una fase di durata sconosciuta ("" = fine)
    caricato = Signal(bool, str, dict)
    generato = Signal(bool, str, list)

    def __init__(self):
        super().__init__()
        # dit = gestore del modello musicale di ACE-Step (AceStepHandler)
        # llm = gestore del modello linguistico (LLMHandler); lm_pronto dice se è caricato
        # gpu = configurazione scelta da ACE-Step in base alla memoria video (fascia, limiti)
        # annulla = evento per interrompere i download quando si chiude la finestra
        self.dit = None
        self.llm = None
        self.lm_pronto = False
        self.gpu = None
        self.modello = ""
        self.annulla = threading.Event()
        self._fase_n = 0
        self._fasi_tot = 1
        self._fase_t0 = 0.0
        self._fase_descr = ""
        self._gen_t0 = 0.0
        self._ultima_desc = ""

    def log(self, testo):
        self.messaggio.emit(testo)

    # ------------------------------------------------------------------
    # Elenco dei file necessari, con dimensione e SHA-256 da Hugging Face
    # ------------------------------------------------------------------
    # Chiede a Hugging Face l'elenco dei file necessari, con dimensione e SHA-256
    # (per i file grandi, salvati con Git LFS). Ogni voce dice: da quale repository,
    # quale file, dove salvarlo in checkpoints, quanto è grande, quale impronta deve avere.
    def _elenco_file(self, modello, nome_lm):
        from huggingface_hub import HfApi
        api = HfApi()
        elenco = []

        def aggiungi(repo, voce, destinazione):
            lfs = getattr(voce, "lfs", None)
            sha = None
            if lfs is not None:
                sha = lfs.get("sha256") if isinstance(lfs, dict) else getattr(lfs, "sha256", None)
            elenco.append({"repo": repo, "percorso": voce.path, "dest": destinazione,
                           "dimensione": int(voce.size or 0), "sha256": sha})

        self.log(f"Leggo l'elenco dei file del repository {REPO_PRINCIPALE}...")
        for voce in api.list_repo_tree(REPO_PRINCIPALE, recursive=True):
            if voce.__class__.__name__ != "RepoFile":
                continue
            p = voce.path
            lm_principale = bool(nome_lm) and REPO_LM[nome_lm][1] and p.startswith(REPO_LM[nome_lm][1])
            if ("/" not in p) or p.startswith(CARTELLE_PRINCIPALI) or lm_principale or \
                    (modello == "acestep-v15-turbo" and p.startswith("acestep-v15-turbo/")):
                aggiungi(REPO_PRINCIPALE, voce, p)

        repo_dit = dict((m[0], m[2]) for m in MODELLI)[modello]
        if repo_dit != REPO_PRINCIPALE:
            self.log(f"Leggo l'elenco dei file del repository {repo_dit}...")
            for voce in api.list_repo_tree(repo_dit, recursive=True):
                if voce.__class__.__name__ == "RepoFile":
                    aggiungi(repo_dit, voce, f"{modello}/{voce.path}")

        if nome_lm and not REPO_LM[nome_lm][1]:
            repo_lm = REPO_LM[nome_lm][0]
            self.log(f"Leggo l'elenco dei file del repository {repo_lm}...")
            for voce in api.list_repo_tree(repo_lm, recursive=True):
                if voce.__class__.__name__ == "RepoFile":
                    aggiungi(repo_lm, voce, f"{nome_lm}/{voce.path}")
        return elenco

    # ------------------------------------------------------------------
    # Download di un file, con connessioni parallele a intervalli di byte
    # ------------------------------------------------------------------
    # Il link di Hugging Face rimanda (redirect) a un indirizzo firmato su un server di
    # distribuzione. Una richiesta di 1 byte (Range: bytes=0-0) dà l'indirizzo finale e
    # dice se il server accetta gli intervalli di byte (risposta 206): senza intervalli
    # non si può scaricare in parallelo.
    def _risolvi_url(self, repo, percorso):
        from huggingface_hub import hf_hub_url
        from huggingface_hub.utils import build_hf_headers
        url = hf_hub_url(repo, percorso)
        r = requests.get(url, headers={**build_hf_headers(), "Range": "bytes=0-0"},
                         stream=True, allow_redirects=True, timeout=(15, 60))
        finale, codice = r.url, r.status_code
        r.close()
        if codice not in (200, 206):
            raise RuntimeError(f"Hugging Face ha risposto {codice} per {percorso}")
        return finale, (codice == 206)

    # Download di un file con N connessioni parallele.
    #  1. Crea il file .parziale già della dimensione finale (truncate).
    #  2. Divide il file in N intervalli; ogni thread scarica il suo e scrive alla sua
    #     posizione (seek) nello stesso file.
    #  3. Il ciclo principale, ogni 0,25 s, calcola velocità (media mobile su 3 s),
    #     tempo residuo e totale, e manda tutto alla finestra.
    #  4. Alla fine controlla la dimensione, verifica SHA-256, e solo allora rinomina
    #     .parziale nel nome definitivo: un file a metà non viene mai scambiato per buono.
    def _scarica_file(self, voce, n, totale_file, gia_fatti, totale_byte):
        dest = os.path.join(CARTELLA_MODELLI, voce["dest"].replace("/", os.sep))
        parziale = dest + ".parziale"
        dimensione = voce["dimensione"]
        os.makedirs(os.path.dirname(dest), exist_ok=True)

        url, intervalli = self._risolvi_url(voce["repo"], voce["percorso"])
        parallelo = intervalli and dimensione >= SOGLIA_PARALLELO
        n_conn = CONNESSIONI if parallelo else 1
        self.log(f"Download {n}/{totale_file}: {voce['dest']} ({mb(dimensione)}), "
                 f"{n_conn} connession{'i' if n_conn > 1 else 'e'}")

        with open(parziale, "wb") as f:
            f.truncate(dimensione)

        stato = {"url": url, "fatti": 0, "errore": None}
        blocco_stato = threading.Lock()

        # Lavoro di un singolo thread: scarica da "inizio" a "fine".
        # Se la connessione cade riprende dal byte a cui era arrivato (fino a 5 tentativi).
        # Se l'indirizzo firmato scade (HTTP 403) ne chiede uno nuovo.
        def segmento(inizio, fine):
            pos = inizio
            tentativi = 0
            sessione = requests.Session()
            while pos <= fine and not self.annulla.is_set() and stato["errore"] is None:
                try:
                    intestazioni = {"Range": f"bytes={pos}-{fine}"} if parallelo else {}
                    r = sessione.get(stato["url"], headers=intestazioni, stream=True, timeout=(15, 60))
                    if r.status_code == 403:
                        # L'indirizzo firmato è scaduto: lo richiedo di nuovo
                        r.close()
                        with blocco_stato:
                            stato["url"], _ = self._risolvi_url(voce["repo"], voce["percorso"])
                        continue
                    if r.status_code not in (200, 206):
                        raise RuntimeError(f"risposta HTTP {r.status_code}")
                    with open(parziale, "r+b") as f:
                        f.seek(pos)
                        for dati in r.iter_content(1024 * 1024):
                            if self.annulla.is_set():
                                return
                            f.write(dati)
                            pos += len(dati)
                            with blocco_stato:
                                stato["fatti"] += len(dati)
                    tentativi = 0
                except Exception as e:
                    tentativi += 1
                    self.log(f"   connessione interrotta a {mb(pos)} ({e}), tentativo {tentativi} di 5")
                    if tentativi >= 5:
                        stato["errore"] = str(e)
                        return
                    time.sleep(2)
                    if not parallelo:
                        # Senza intervalli di byte si riparte da zero
                        with blocco_stato:
                            stato["fatti"] -= pos - inizio
                        pos = inizio

        if parallelo:
            passo = dimensione // n_conn
            limiti = [(i * passo, (i + 1) * passo - 1 if i < n_conn - 1 else dimensione - 1)
                      for i in range(n_conn)]
        else:
            limiti = [(0, dimensione - 1)]
        thread = [threading.Thread(target=segmento, args=l, daemon=True) for l in limiti]
        t0 = time.time()
        for t in thread:
            t.start()

        # Misura della velocità: coppie (istante, byte scaricati) degli ultimi 3 secondi.
        campioni = [(t0, 0)]
        prossimo_log = 0.25
        while any(t.is_alive() for t in thread):
            time.sleep(0.25)
            adesso, fatti = time.time(), stato["fatti"]
            campioni.append((adesso, fatti))
            campioni = [c for c in campioni if adesso - c[0] <= 3.0]
            dt = campioni[-1][0] - campioni[0][0]
            velocita = (campioni[-1][1] - campioni[0][1]) / dt if dt > 0 else 0
            resto = (dimensione - fatti) / velocita if velocita > 0 else 0
            fine_stimata = (datetime.datetime.now() + datetime.timedelta(seconds=resto)).strftime("%H:%M:%S")
            tot_fatti = gia_fatti + fatti
            self.progresso.emit(
                int(tot_fatti / totale_byte * 1000) if totale_byte else 0,
                f"Download {n}/{totale_file}: {voce['dest']}  |  {mb(fatti)} / {mb(dimensione)} "
                f"({fatti / dimensione * 100:.1f} %)  |  {velocita / 1024**2:.1f} MB/s  |  "
                f"fine file {fine_stimata}  |  totale {gb(tot_fatti)} / {gb(totale_byte)}")
            if dimensione and fatti / dimensione >= prossimo_log:
                self.log(f"   {voce['dest']}: {fatti / dimensione * 100:.0f} %, "
                         f"{velocita / 1024**2:.1f} MB/s")
                prossimo_log += 0.25

        if self.annulla.is_set():
            raise RuntimeError("Download annullato.")
        if stato["errore"]:
            raise RuntimeError(f"Download di {voce['dest']} non riuscito: {stato['errore']}")
        if os.path.getsize(parziale) != dimensione or stato["fatti"] != dimensione:
            raise RuntimeError(f"Download di {voce['dest']} incompleto: "
                               f"{stato['fatti']} byte su {dimensione}")
        durata = time.time() - t0
        self.log(f"   completato in {durata:.0f} s, media {dimensione / max(durata, 0.001) / 1024**2:.1f} MB/s")

        if voce["sha256"]:
            self._verifica_sha(parziale, voce, n, totale_file)
        os.replace(parziale, dest)

    # Calcola lo SHA-256 del file scaricato a blocchi da 16 MB e lo confronta con quello
    # dichiarato da Hugging Face. Se non coincide il file viene cancellato.
    def _verifica_sha(self, percorso, voce, n, totale_file):
        dimensione = voce["dimensione"]
        h = hashlib.sha256()
        letti = 0
        t0 = time.time()
        with open(percorso, "rb") as f:
            while True:
                dati = f.read(16 * 1024 * 1024)
                if not dati:
                    break
                h.update(dati)
                letti += len(dati)
                self.progresso.emit(int(letti / dimensione * 1000),
                                    f"Verifica SHA-256 {n}/{totale_file}: {voce['dest']}  |  "
                                    f"{mb(letti)} / {mb(dimensione)} ({letti / dimensione * 100:.0f} %)")
        if h.hexdigest() != voce["sha256"]:
            os.remove(percorso)
            raise RuntimeError(f"SHA-256 di {voce['dest']} non corrisponde: file scartato.")
        self.log(f"   SHA-256 verificato in {time.time() - t0:.1f} s")

    # Confronta l'elenco con i file già presenti (stesso nome e stessa dimensione) e
    # scarica solo quelli mancanti, uno alla volta. Se Hugging Face non risponde (niente
    # rete) prosegue con i file presenti, segnalandolo nel registro.
    def _prepara_file(self, modello, nome_lm):
        try:
            elenco = self._elenco_file(modello, nome_lm)
        except Exception as e:
            self.log(f"ATTENZIONE: non riesco a leggere l'elenco dei file da Hugging Face ({e}).")
            self.log("Proseguo con i file già presenti sul disco, senza verificarli.")
            return None

        mancanti, presenti = [], 0
        for voce in elenco:
            percorso = os.path.join(CARTELLA_MODELLI, voce["dest"].replace("/", os.sep))
            if os.path.exists(percorso) and os.path.getsize(percorso) == voce["dimensione"]:
                presenti += 1
            else:
                mancanti.append(voce)
        totale = sum(v["dimensione"] for v in mancanti)
        self.log(f"File necessari: {len(elenco)}. Già presenti e della dimensione giusta: {presenti}. "
                 f"Da scaricare: {len(mancanti)}, in tutto {gb(totale)}.")
        for voce in mancanti:
            self.log(f"   da scaricare: {voce['dest']} ({mb(voce['dimensione'])})")

        fatti = 0
        for i, voce in enumerate(mancanti, start=1):
            self._scarica_file(voce, i, len(mancanti), fatti, totale)
            fatti += voce["dimensione"]
        if mancanti:
            self.log(f"Download completato: {gb(totale)}.")
        return elenco

    # ------------------------------------------------------------------
    # Fasi del caricamento: avvolgo le funzioni che caricano i pesi
    # ------------------------------------------------------------------
    # Fasi del caricamento. ACE-Step non comunica a che punto è dentro una fase, ma
    # le fasi sono note: pesi del modello, decodificatore audio, codificatore del testo,
    # modello linguistico. Per ognuna si registrano durata e memoria prima e dopo.
    def _inizio_fase(self, descrizione):
        self._fase_n += 1
        self._fase_t0 = time.time()
        self._fase_descr = descrizione
        testo = f"Caricamento, fase {self._fase_n} di {self._fasi_tot}: {descrizione}"
        self.log(testo)
        self.log(f"   prima: {stato_memoria()}")
        self.progresso.emit(int((self._fase_n - 1) / self._fasi_tot * 1000), testo)
        self.fase.emit(testo)

    def _fine_fase(self):
        self.log(f"   {self._fase_descr}: {time.time() - self._fase_t0:.1f} s")
        self.log(f"   dopo:  {stato_memoria()}")
        self.fase.emit("")
        self.progresso.emit(int(min(self._fase_n, self._fasi_tot) / self._fasi_tot * 1000),
                            f"Caricamento, fase {self._fase_n} di {self._fasi_tot} completata")

    # Restituisce un "involucro" della classe indicata: si comporta come l'originale, ma
    # quando ACE-Step chiama from_pretrained() (cioè carica dei pesi dal disco) segnala
    # inizio e fine della fase. Così si vedono le fasi senza modificare il codice di ACE-Step.
    def _sorveglia(self, classe, descrizione):
        motore = self

        class Sorvegliato:
            def __getattr__(self, nome):
                return getattr(classe, nome)

            def from_pretrained(self, percorso, *args, **kwargs):
                motore._inizio_fase(f"{descrizione} ({os.path.basename(str(percorso))})")
                risultato = classe.from_pretrained(percorso, *args, **kwargs)
                motore._fine_fase()
                return risultato
        return Sorvegliato()

    # ------------------------------------------------------------------
    # CARICAMENTO DI UN MODELLO (chiamato dalla finestra, gira nel thread di lavoro)
    #  0. Configurazione: ACE-Step sceglie la fascia in base alla memoria video e decide
    #     offload in RAM, quantizzazione INT8, compilazione e modello linguistico.
    #  1. File: verifica ed eventuale download.
    #  2. Memoria: se non c'è abbastanza memoria (Windows: RAM + file di paging, Linux:
    #     RAM + swap), si ferma qui con i numeri, invece di cadere a metà (su Windows
    #     con l'errore 1455).
    #  3. Caricamento a fasi del modello musicale (initialize_service di ACE-Step).
    #  4. Modello linguistico, una sola volta: resta in memoria anche se si cambia modello.
    @Slot(str)
    def carica(self, modello):
        try:
            self.annulla.clear()
            if not torch.cuda.is_available():
                self.caricato.emit(False, "CUDA non disponibile: la scheda video non è utilizzabile.", {})
                return

            from acestep.gpu_config import (get_gpu_config, set_global_gpu_config,
                                            VRAM_AUTO_OFFLOAD_THRESHOLD_GB)
            import acestep.handler as modulo_handler
            from acestep.handler import AceStepHandler
            from acestep.llm_inference import LLMHandler

            if self.gpu is None:
                self.gpu = get_gpu_config()
                set_global_gpu_config(self.gpu)
            gpu = self.gpu
            scarico_cpu = 0 < gpu.gpu_memory_gb < VRAM_AUTO_OFFLOAD_THRESHOLD_GB
            quantizzazione = "int8_weight_only" if gpu.quantization_default else None
            compila = quantizzazione is not None    # ACE-Step lo richiede con la quantizzazione
            nome_lm = gpu.recommended_lm_model if (gpu.init_lm_default and not self.lm_pronto) else ""
            if nome_lm and nome_lm not in REPO_LM:
                self.log(f"Il modello linguistico {nome_lm} non è previsto da questo programma: lo salto.")
                nome_lm = ""

            self.log(f"Scheda video: {torch.cuda.get_device_name(0)}, {gpu.gpu_memory_gb:.2f} GB, "
                     f"fascia ACE-Step: {gpu.tier}")
            self.log(f"Configurazione: parte del modello nella RAM di sistema = {'sì' if scarico_cpu else 'no'}; "
                     f"modello DiT fuori dalla scheda quando non serve = "
                     f"{'sì' if gpu.offload_dit_to_cpu_default else 'no'}; "
                     f"quantizzazione = {quantizzazione or 'no'}; compilazione = {'sì' if compila else 'no'}; "
                     f"modello linguistico = {gpu.recommended_lm_model or 'nessuno'} "
                     f"(motore {gpu.recommended_backend})")

            # 1. File: verifica ed eventuale download
            self.progresso.emit(0, "Verifica dei file dei modelli...")
            elenco = self._prepara_file(modello, nome_lm)
            # ACE-Step considera completo il pacchetto principale solo se esiste la cartella
            # del modello linguistico 1,7B, che su questa scheda non si usa: la creo vuota.
            segnaposto = os.path.join(CARTELLA_MODELLI, "acestep-5Hz-lm-1.7B")
            if nome_lm != "acestep-5Hz-lm-1.7B" and not os.path.isdir(segnaposto):
                os.makedirs(segnaposto, exist_ok=True)
                self.log("Creata la cartella vuota acestep-5Hz-lm-1.7B: evita che ACE-Step scarichi "
                         "3,7 GB di un modello che su questa scheda non usa.")

            # 2. Controllo della memoria impegnabile prima di caricare
            # Al primo caricamento vanno in memoria tutti i pesi più circa 3 GB di PyTorch e CUDA;
            # ai cambi di modello successivi solo i pesi del nuovo modello musicale.
            primo_caricamento = self.dit is None or getattr(self.dit, "vae", None) is None
            if elenco is not None:
                if primo_caricamento:
                    pesi = [v for v in elenco if v["percorso"].endswith(".safetensors")]
                else:
                    pesi = [v for v in elenco if v["dest"].startswith(modello + "/")
                            and v["percorso"].endswith(".safetensors")]
                da_caricare = sum(v["dimensione"] for v in pesi)
                richiesta = da_caricare + (MARGINE_RUNTIME if primo_caricamento else 0)
                limite, disponibile = memoria_impegnabile()
                self.log(f"Memoria, {NOME_MEMORIA}: totale {gb(limite)}, "
                         f"disponibile {gb(disponibile)}, richiesta stimata {gb(richiesta)} "
                         f"(pesi {gb(da_caricare)}"
                         f"{' + circa 3 GB per PyTorch e CUDA' if primo_caricamento else ''}).")
                if limite and disponibile < richiesta:
                    if WINDOWS:
                        rimedio = (f"Limite attuale di Windows (RAM + file di paging): {gb(limite)}.\n"
                                   "Rimedio: aumentare il file di paging (Sistema > Impostazioni di sistema "
                                   "avanzate > Prestazioni > Avanzate > Memoria virtuale) e riavviare il PC.")
                    else:
                        rimedio = (f"Totale attuale (RAM + swap): {gb(limite)}.\n"
                                   "Rimedio: chiudere altri programmi oppure aumentare la dimensione "
                                   "della swap (in Linux Mint il file /swapfile).")
                    self.caricato.emit(False,
                        f"Memoria insufficiente ({NOME_MEMORIA}).\n"
                        f"Disponibile: {gb(disponibile)}. Richiesta stimata: {gb(richiesta)}.\n"
                        + rimedio, {})
                    return

            # 3. Caricamento a fasi
            self._fase_n = 0
            fasi_dit = 2 if primo_caricamento else 1       # pesi DiT + decodificatore audio
            fasi_testo = 1 if primo_caricamento else 0     # codificatore del testo
            self._fasi_tot = fasi_dit + fasi_testo + (1 if nome_lm else 0)
            if self.dit is None:
                # Il gestore di ACE-Step si crea una volta sola. Subito dopo sostituisco il metodo che
                # sceglie il tipo numerico del decodificatore audio: ACE-Step userebbe bfloat16, che dà
                # ai campioni solo 8 bit di mantissa (misurato: 4.198 valori distinti in 30 secondi).
                # Con float32 i campioni escono a piena precisione e la conversione a 16 bit ha senso.
                self.dit = AceStepHandler()
                # Decodificatore audio sempre in float32 (ACE-Step usa bfloat16 sulla scheda video,
                # che dà solo 8 bit di mantissa ai campioni audio)
                self.dit._get_vae_dtype = types.MethodType(lambda _self, device=None: torch.float32, self.dit)
                self.log("Decodificatore audio impostato in float32 (ACE-Step userebbe bfloat16).")
            flash = self.dit.is_flash_attention_available("cuda")
            self.log(f"Flash-attention: {'disponibile' if flash else 'non disponibile, uso SDPA'}")

            # Installo gli involucri che segnalano le fasi, chiamo ACE-Step, e nel blocco finally
            # rimetto SEMPRE le classi originali, anche in caso di errore.
            originali = (modulo_handler.AutoModel, modulo_handler.AutoencoderOobleck)
            modulo_handler.AutoModel = self._sorveglia(originali[0], "pesi")
            modulo_handler.AutoencoderOobleck = self._sorveglia(originali[1], "decodificatore audio")
            t0 = time.time()
            try:
                stato, ok = self.dit.initialize_service(
                    project_root=CARTELLA_ACESTEP,
                    config_path=modello,
                    device="cuda",
                    use_flash_attention=flash,
                    compile_model=compila,
                    offload_to_cpu=scarico_cpu,
                    offload_dit_to_cpu=gpu.offload_dit_to_cpu_default,
                    quantization=quantizzazione,
                )
            finally:
                modulo_handler.AutoModel, modulo_handler.AutoencoderOobleck = originali
                self.fase.emit("")
            if not ok:
                self.caricato.emit(False, f"Caricamento di {modello} non riuscito:\n{ripara_testo(stato)}", {})
                return
            self.modello = modello
            self.log(f"Modello {modello} pronto in {time.time() - t0:.1f} s.")

            # 4. Modello linguistico (una sola volta)
            if nome_lm:
                self._inizio_fase(f"modello linguistico {nome_lm}, motore {gpu.recommended_backend}")
                self.llm = LLMHandler()
                try:
                    stato_lm, ok_lm = self.llm.initialize(
                        checkpoint_dir=CARTELLA_MODELLI,
                        lm_model_path=nome_lm,
                        backend=gpu.recommended_backend,
                        device="cuda",
                        offload_to_cpu=scarico_cpu,
                        dtype=None,
                    )
                finally:
                    self._fine_fase()
                self.lm_pronto = bool(ok_lm)
                self.log("Modello linguistico pronto." if ok_lm
                         else f"Modello linguistico NON caricato: {ripara_testo(str(stato_lm))}")

            self.log(f"Stato finale: {stato_memoria()}")
            info = {
                "modello": modello,
                "lm": self.lm_pronto,
                "durata_max": gpu.max_duration_with_lm if self.lm_pronto else gpu.max_duration_without_lm,
                "versioni_max": gpu.max_batch_size_with_lm if self.lm_pronto else gpu.max_batch_size_without_lm,
            }
            self.caricato.emit(True, "", info)
        except Exception:
            self.fase.emit("")
            self.caricato.emit(False, ripara_testo(traceback.format_exc()), {})

    # ------------------------------------------------------------------
    # Funzione passata ad ACE-Step come "progress": ACE-Step la chiama con una frazione
    # 0-1 e una descrizione. Ogni nuova descrizione va nel registro con il tempo trascorso.
    def _progresso_generazione(self, valore, desc=None, *args, **kwargs):
        try:
            frazione = max(0.0, min(1.0, float(valore)))
        except (TypeError, ValueError):
            frazione = 0.0
        descrizione = ripara_testo(str(desc or ""))
        adesso = time.time()
        if descrizione and descrizione != self._ultima_desc:
            self.log(f"   {adesso - self._gen_t0:6.1f} s  {descrizione}")
            self._ultima_desc = descrizione
        self.progresso.emit(int(frazione * 1000),
                            f"Generazione {frazione * 100:.0f} %  |  {descrizione}  |  "
                            f"{adesso - self._gen_t0:.0f} s trascorsi")

    # GENERAZIONE (chiamata dalla finestra con il dizionario p dei parametri)
    #  - Testo vuoto  -> brano strumentale ("[Instrumental]").
    #  - Modello linguistico spento -> anche use_cot_* = False: ACE-Step non riscrive lo
    #    stile e non stima BPM/tonalità/lingua, il modello musicale riceve lo stile così com'è.
    #  - Seme -1 -> casuale; altrimenti seme, seme+1, ... per le varie versioni.
    #  - save_dir=None: ACE-Step non salva niente, il WAV lo scrive il programma in PCM 16 bit.
    @Slot(dict)
    def genera(self, p):
        try:
            from acestep.inference import GenerationParams, GenerationConfig, generate_music

            turbo = "turbo" in self.modello
            testo = p["testo"].strip()
            strumentale = (testo == "")
            usa_lm = p["usa_lm"] and self.lm_pronto
            parametri = GenerationParams(
                timesignature=p["metrica"],
                use_cot_metas=usa_lm,
                use_cot_caption=usa_lm,
                use_cot_language=usa_lm,
                task_type="text2music",
                caption=p["stile"],
                lyrics=testo if testo else "[Instrumental]",
                instrumental=strumentale,
                vocal_language=p["lingua"],
                bpm=p["bpm"] if p["bpm"] > 0 else None,
                keyscale=p["tonalita"],
                duration=float(p["durata"]) if p["durata"] > 0 else -1.0,
                inference_steps=p["passi"],
                seed=p["seme"],
                shift=3.0 if turbo else 1.0,
                thinking=usa_lm,
            )
            n = p["versioni"]
            if p["seme"] < 0:
                config = GenerationConfig(batch_size=n, use_random_seed=True, audio_format="wav")
            else:
                config = GenerationConfig(batch_size=n, use_random_seed=False,
                                          seeds=[p["seme"] + i for i in range(n)], audio_format="wav")
            # Il file lo scrivo io (PCM 16 bit con dither): ad ACE-Step non passo una cartella

            self.log(f"Generazione: modello {self.modello}, {p['passi']} passi, "
                     f"durata {'automatica' if p['durata'] <= 0 else str(p['durata']) + ' s'}, "
                     f"{n} version{'i' if n > 1 else 'e'}, seme {'casuale' if p['seme'] < 0 else p['seme']}, "
                     f"metrica {TESTO_METRICA.get(p['metrica'], 'automatica')}, "
                     f"modello linguistico {'sì' if usa_lm else 'no'}, "
                     f"{'strumentale' if strumentale else 'con testo cantato'}")
            self.log(f"   prima: {stato_memoria()}")
            os.makedirs(CARTELLA_BRANI, exist_ok=True)
            self._gen_t0 = time.time()
            self._ultima_desc = ""
            risultato = generate_music(self.dit, self.llm, parametri, config,
                                       save_dir=None, progress=self._progresso_generazione)
            tempo = time.time() - self._gen_t0
            self.log(f"   dopo:  {stato_memoria()}")
            if not risultato.success:
                self.generato.emit(False, ripara_testo(str(risultato.error or risultato.status_message)), [])
                return

            # Valori decisi dal modello linguistico (BPM, tonalità, metrica, durata, lingua) e
            # stile riscritto: vanno nel registro e nel file .txt del brano.
            meta = risultato.extra_outputs.get("lm_metadata") or {}
            if not isinstance(meta, dict):
                meta = {}
            valori_lm = {k: v for k, v in meta.items()
                         if k in ("bpm", "keyscale", "duration", "timesignature", "vocal_language", "language")}
            stile_lm = str(meta.get("caption") or "").strip()
            if usa_lm:
                if valori_lm:
                    self.log("   valori ricavati dal modello linguistico: "
                             + ", ".join(f"{k} = {v}" for k, v in valori_lm.items()))
                if stile_lm:
                    self.log("   stile riscritto dal modello linguistico (è quello usato dal modello musicale):")
                    self.log("      " + stile_lm)
            tempi = {k: v for k, v in (risultato.extra_outputs.get("time_costs") or {}).items()
                     if isinstance(v, (int, float))}
            for chiave, valore in tempi.items():
                self.log(f"   tempo {chiave}: {valore:.2f} s")

            # Salvataggio: un WAV per ogni versione, nome = data_ora_vN.wav, più il file .txt
            # con tutti i parametri (per poter rigenerare lo stesso brano).
            orario = datetime.datetime.now()
            brani = []
            for i, audio in enumerate(risultato.audios, start=1):
                tensore = audio.get("tensor")
                if tensore is None:
                    self.log(f"   ATTENZIONE: ACE-Step non ha restituito l'audio della versione {i}.")
                    continue
                sr = int(audio.get("sample_rate", 48000))
                nome = orario.strftime("%Y%m%d_%H%M%S") + f"_v{i}.wav"
                nuovo = os.path.join(CARTELLA_BRANI, nome)
                picco, tagliati = scrivi_pcm16(nuovo, tensore, sr)
                durata = tensore.shape[-1] / sr
                canali = tensore.shape[0] if tensore.dim() > 1 else 1
                self.log(f"   versione {i}: {sr} Hz, {canali} canali, {durata:.2f} s, tipo in uscita da ACE-Step "
                         f"{str(tensore.dtype).replace('torch.', '')}, picco {20 * numpy.log10(max(picco, 1e-12)):.2f} dBFS; "
                         f"scritto PCM 16 bit con dither TPDF, campioni oltre il fondo scala: {tagliati}")
                seme = (audio.get("params") or {}).get("seed")
                brano = {
                    "file": nuovo,
                    "ora": orario.strftime("%H:%M:%S"),
                    "modello": self.modello,
                    "durata": durata,
                    "seme": seme if seme is not None else -1,
                    "bpm": meta.get("bpm") or p["bpm"] or "",
                    "tonalita": meta.get("keyscale") or p["tonalita"] or "",
                    "metrica": TESTO_METRICA.get(str(meta.get("timesignature") or p["metrica"]).strip(),
                                                 str(meta.get("timesignature") or "")),
                    "parametri": dict(p),
                    "sr": sr,
                    "canali": canali,
                    "tempo": tempo,
                    "valori_lm": valori_lm,
                    "stile_lm": stile_lm,
                    "usa_lm": usa_lm,
                    "turbo": turbo,
                }
                self._scrivi_scheda(brano)
                brani.append(brano)
            self.generato.emit(True, f"Generazione completata in {tempo:.1f} s.", brani)
        except Exception:
            self.generato.emit(False, ripara_testo(traceback.format_exc()), [])

    # File .txt accanto al WAV: formato, tempi, parametri impostati, risultato, valori del
    # modello linguistico, stile e testo originali.
    @staticmethod
    def _scrivi_scheda(brano):
        """Salva accanto al WAV un file di testo con i parametri usati."""
        p = brano["parametri"]
        righe = [
            f"Generatore di musica IA {VERSIONE} - LTZ",
            f"Data e ora: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            f"File: {os.path.basename(brano['file'])}",
            f"Formato: WAV PCM 16 bit, {brano['sr']} Hz, {brano['canali']} canali, dither TPDF; "
            f"decodificatore audio in float32",
            f"Tempo di generazione: {brano['tempo']:.1f} s",
            "",
            "PARAMETRI IMPOSTATI",
            f"Modello: {brano['modello']}",
            f"Seme: {brano['seme']}",
            f"Durata richiesta: {'automatica' if p['durata'] <= 0 else str(p['durata']) + ' s'}",
            f"BPM: {'automatico' if p['bpm'] <= 0 else p['bpm']}",
            f"Metrica: {TESTO_METRICA.get(p['metrica'], 'automatica')}",
            f"Tonalità: {p['tonalita'] or 'automatica'}",
            f"Lingua della voce: {p['lingua']}",
            f"Passi: {p['passi']}",
            f"Shift: {3.0 if brano['turbo'] else 1.0}",
            f"Versioni per generazione: {p['versioni']}",
            f"Modello linguistico: {'sì' if brano['usa_lm'] else 'no'}",
            "",
            "RISULTATO",
            f"Durata: {brano['durata']:.2f} s",
            f"BPM: {brano['bpm']}",
            f"Metrica: {brano['metrica']}",
            f"Tonalità: {brano['tonalita']}",
        ]
        if brano["usa_lm"]:
            righe += ["", "VALORI DEL MODELLO LINGUISTICO"]
            righe += [f"{k}: {v}" for k, v in brano["valori_lm"].items()]
            righe += ["Stile riscritto (usato dal modello musicale):", brano["stile_lm"] or "(nessuno)"]
        righe += [
            "",
            "STILE (prompt)",
            p["stile"],
            "",
            "TESTO",
            p["testo"] if p["testo"].strip() else "(strumentale)",
        ]
        with open(os.path.splitext(brano["file"])[0] + ".txt", "w", encoding="utf-8") as f:
            f.write("\n".join(righe) + "\n")


# ---------------------------------------------------------------------------
# Finestra principale
# ---------------------------------------------------------------------------
# =============================================================================
#  FINESTRA
#  Gira nel thread principale (quello di Qt). Non fa mai lavoro pesante: raccoglie i
#  parametri, li manda al Motore con i segnali e aggiorna l'interfaccia quando il
#  Motore risponde.
#  Segnali verso il Motore:
#   richiesta_carica(str) ... nome del modello da caricare
#   richiesta_genera(dict) .. parametri della generazione
#  nuovo_messaggio(str) porta nel registro i messaggi di ACE-Step (libreria loguru),
#  che possono arrivare da qualunque thread.
# =============================================================================
class Finestra(QMainWindow):
    richiesta_carica = Signal(str)
    richiesta_genera = Signal(dict)
    nuovo_messaggio = Signal(str)

    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"Generatore di musica IA {VERSIONE} - LTZ")
        self.resize(1500, 1000)
        self.brani = []
        self.modello_caricato = ""
        self.occupato = False
        self.fase_testo = ""
        self.fase_t0 = 0.0

        self._crea_menu()
        self._crea_interfaccia()

        # Thread del motore
        # Creazione del thread di lavoro: il Motore viene "spostato" nel QThread, così i suoi
        # slot girano lì. Poi si collegano i segnali nei due sensi e si avvia il thread.
        self.thread_motore = QThread()
        self.motore = Motore()
        self.motore.moveToThread(self.thread_motore)
        self.richiesta_carica.connect(self.motore.carica)
        self.richiesta_genera.connect(self.motore.genera)
        self.motore.messaggio.connect(self.scrivi_log)
        self.motore.progresso.connect(self.aggiorna_progresso)
        self.motore.fase.connect(self.cambia_fase)
        self.motore.caricato.connect(self.fine_caricamento)
        self.motore.generato.connect(self.fine_generazione)
        self.nuovo_messaggio.connect(self.scrivi_log)
        self.thread_motore.start()

        # I messaggi di ACE-Step (loguru) finiscono nel registro della finestra
        try:
            # ACE-Step scrive i suoi messaggi con loguru: aggiungo una destinazione che li manda
            # nel registro della finestra, preceduti da "[ACE-Step]".
            from loguru import logger
            logger.add(lambda m: self.nuovo_messaggio.emit("   [ACE-Step] " + str(m).rstrip()),
                       level="INFO", format="{message}")
        except Exception:
            pass

        # Lettore audio (sounddevice)
        # Lettore audio con sounddevice (PySide6-Essentials non contiene il modulo audio di Qt).
        # Il brano si carica tutto in memoria; la posizione si calcola dal tempo trascorso
        # dall'avvio della riproduzione (time.monotonic).
        self.audio_dati = None
        self.audio_sr = 48000
        self.audio_inizio = 0.0
        self.audio_avvio = None
        self.timer_lettore = QTimer(self)
        self.timer_lettore.timeout.connect(self.aggiorna_lettore)
        self.timer_lettore.start(100)

        # Indicatore di memoria e cronometro delle fasi
        # Ogni 0,5 s aggiorna la riga della memoria e, durante una fase di durata sconosciuta,
        # i secondi trascorsi.
        self.timer_memoria = QTimer(self)
        self.timer_memoria.timeout.connect(self.aggiorna_memoria)
        self.timer_memoria.start(500)
        self.aggiorna_memoria()

        self.scrivi_log(f"Generatore di musica IA {VERSIONE} "
                        f"({'eseguibile ' + sys.executable if ESEGUIBILE else 'script ' + os.path.abspath(__file__)})")
        if WINDOWS:
            sistema = f"Windows {platform.version()}"
        else:
            try:
                sistema = platform.freedesktop_os_release().get("PRETTY_NAME", "Linux")
            except Exception:
                sistema = "Linux"
            sistema += f", kernel {platform.release()}, glibc {platform.libc_ver()[1]}"
        self.scrivi_log(f"Sistema: {sistema}")
        driver = driver_nvidia()
        self.scrivi_log(f"Python {sys.version.split()[0]}, PyTorch {torch.__version__}, "
                        f"CUDA {torch.version.cuda}, driver NVIDIA {driver or 'non rilevato (nvidia-smi)'}")
        try:
            uscita = sounddevice.query_devices(kind="output")
            self.scrivi_log(f"Uscita audio: {uscita['name']}, {uscita['default_samplerate']:.0f} Hz "
                            f"(PortAudio {sounddevice.get_portaudio_version()[1]})")
        except Exception as e:
            self.scrivi_log(f"ATTENZIONE: nessuna uscita audio utilizzabile ({e})")
        voce = voce_menu_linux()
        if voce:
            self.scrivi_log(voce)
        self.scrivi_log(f"Modelli in: {CARTELLA_MODELLI}")
        self.scrivi_log(f"Brani in:   {CARTELLA_BRANI}")
        self.scrivi_log(f"Memoria all'avvio: {stato_memoria()}")
        # All'avvio carica subito il modello Turbo (il primo dell'elenco).
        QTimer.singleShot(200, lambda: self.carica_modello(MODELLI[0][0]))

    # ---------------- costruzione interfaccia ----------------
    def _crea_menu(self):
        menu = self.menuBar().addMenu("?")
        azione = QAction("Informazioni sul programma", self)
        azione.triggered.connect(self.informazioni)
        menu.addAction(azione)

    # Disposizione della finestra:
    #  +-----------------------------------+---------------------------------------+
    #  | Modello                           | Tabella dei brani della sessione      |
    #  | Stile                             | Ascolta / Stop / Salva / Riusa / ...  |
    #  | Testo cantato                     | Cursore di posizione e tempo          |
    #  | Parametri (lingua, durata, BPM,   | Registro dettagliato                  |
    #  |   tonalità, passi, seme, versioni,|                                       |
    #  |   metrica, modello linguistico)   |                                       |
    #  | [GENERA]                          |                                       |
    #  +-----------------------------------+---------------------------------------+
    #  | Barra di avanzamento (percentuale)                                        |
    #  | Riga di stato (cosa sta succedendo, con i dati)                            |
    #  | Riga della memoria (VRAM, RAM, impegnata)                                  |
    #  +---------------------------------------------------------------------------+
    def _crea_interfaccia(self):
        centrale = QWidget()
        self.setCentralWidget(centrale)
        verticale = QVBoxLayout(centrale)
        principale = QHBoxLayout()
        verticale.addLayout(principale, 1)

        # ---- colonna sinistra: cosa generare ----
        sinistra = QVBoxLayout()
        principale.addLayout(sinistra, 5)

        riga_modello = QHBoxLayout()
        riga_modello.addWidget(QLabel("Modello:"))
        # Un solo campo per il modello: mostra quello in uso; se lo cambi, il modello nuovo
        # viene caricato subito. Se il caricamento fallisce, torna a mostrare quello di prima.
        self.combo_modello = QComboBox()
        for nome, descrizione, _ in MODELLI:
            self.combo_modello.addItem(descrizione, nome)
        self.combo_modello.activated.connect(self.modello_scelto)
        riga_modello.addWidget(self.combo_modello, 1)
        sinistra.addLayout(riga_modello)

        sinistra.addWidget(QLabel("Stile (genere, strumenti, tipo di voce, atmosfera; in inglese funziona meglio):"))
        self.campo_stile = QPlainTextEdit()
        self.campo_stile.setPlaceholderText("es. upbeat electronic jingle, synth bass, bright female vocal, 120 bpm")
        self.campo_stile.setFixedHeight(100)
        sinistra.addWidget(self.campo_stile)

        sinistra.addWidget(QLabel("Testo cantato (vuoto = brano strumentale). Tag di struttura: [verse], [chorus], [bridge]:"))
        self.campo_testo = QPlainTextEdit()
        self.campo_testo.setPlaceholderText("[verse]\n...\n\n[chorus]\n...")
        sinistra.addWidget(self.campo_testo, 1)

        gruppo = QGroupBox("Parametri")
        griglia = QGridLayout(gruppo)
        sinistra.addWidget(gruppo)

        self.combo_lingua = QComboBox()
        for codice, nome in LINGUE:
            self.combo_lingua.addItem(nome, codice)
        # Campi numerici: il valore minimo di ciascuno ha un testo speciale
        # ("Automatica", "Automatico", "Casuale") che significa "decide il modello".
        self.spin_durata = QSpinBox()
        self.spin_durata.setRange(0, 480)
        self.spin_durata.setSingleStep(5)
        self.spin_durata.setSuffix(" s")
        self.spin_durata.setSpecialValueText("Automatica")
        self.spin_durata.setValue(30)
        self.spin_bpm = QSpinBox()
        self.spin_bpm.setRange(29, 300)
        self.spin_bpm.setSpecialValueText("Automatico")
        self.spin_bpm.setValue(29)
        self.combo_metrica = QComboBox()
        for codice, nome in METRICHE:
            self.combo_metrica.addItem(nome, codice)
        self.combo_tonalita = QComboBox()
        self.combo_tonalita.addItem("Automatica", "")
        for nota, _ in NOTE:
            for modo in ("major", "minor"):
                chiave = f"{nota} {modo}"
                self.combo_tonalita.addItem(testo_tonalita(chiave), chiave)
        self.spin_passi = QSpinBox()
        self.spin_passi.setRange(1, 20)
        self.spin_passi.setValue(8)
        self.spin_seme = QSpinBox()
        self.spin_seme.setRange(-1, 2_000_000_000)
        self.spin_seme.setSpecialValueText("Casuale")
        self.spin_seme.setValue(-1)
        self.spin_versioni = QSpinBox()
        self.spin_versioni.setRange(1, 2)
        self.spin_versioni.setValue(1)
        self.check_lm = QCheckBox("Usa il modello linguistico (ricava BPM, metrica, tonalità, lingua, "
                                  "riscrive lo stile e prepara la struttura)")
        self.check_lm.setChecked(True)

        griglia.addWidget(QLabel("Lingua della voce:"), 0, 0)
        griglia.addWidget(self.combo_lingua, 0, 1)
        griglia.addWidget(QLabel("Durata:"), 0, 2)
        griglia.addWidget(self.spin_durata, 0, 3)
        griglia.addWidget(QLabel("BPM:"), 1, 0)
        griglia.addWidget(self.spin_bpm, 1, 1)
        griglia.addWidget(QLabel("Tonalità:"), 1, 2)
        griglia.addWidget(self.combo_tonalita, 1, 3)
        griglia.addWidget(QLabel("Passi:"), 2, 0)
        griglia.addWidget(self.spin_passi, 2, 1)
        griglia.addWidget(QLabel("Seme:"), 2, 2)
        griglia.addWidget(self.spin_seme, 2, 3)
        griglia.addWidget(QLabel("Versioni per generazione:"), 3, 0)
        griglia.addWidget(self.spin_versioni, 3, 1)
        griglia.addWidget(QLabel("Metrica:"), 3, 2)
        griglia.addWidget(self.combo_metrica, 3, 3)
        griglia.addWidget(self.check_lm, 4, 0, 1, 4)

        self.pulsante_genera = QPushButton("GENERA")
        self.pulsante_genera.setMinimumHeight(48)
        carattere = self.pulsante_genera.font()
        carattere.setPointSize(carattere.pointSize() + 3)
        carattere.setBold(True)
        self.pulsante_genera.setFont(carattere)
        self.pulsante_genera.clicked.connect(self.genera)
        sinistra.addWidget(self.pulsante_genera)

        # ---- colonna destra: risultati e registro ----
        destra = QVBoxLayout()
        principale.addLayout(destra, 6)

        destra.addWidget(QLabel("Brani generati in questa sessione:"))
        # Tabella dei brani: una riga per brano; doppio clic = ascolta.
        self.tabella = QTableWidget(0, 8)
        self.tabella.setHorizontalHeaderLabels(["Ora", "Modello", "Durata", "Seme", "BPM", "Metrica",
                                                "Tonalità", "Stile"])
        self.tabella.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tabella.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tabella.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tabella.verticalHeader().setVisible(False)
        intestazione = self.tabella.horizontalHeader()
        for c in range(7):
            intestazione.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        intestazione.setSectionResizeMode(7, QHeaderView.Stretch)
        self.tabella.itemSelectionChanged.connect(self.selezione_cambiata)
        self.tabella.cellDoubleClicked.connect(lambda r, c: self.ascolta())
        destra.addWidget(self.tabella, 2)

        riga_pulsanti = QHBoxLayout()
        self.pulsante_ascolta = QPushButton("Ascolta")
        self.pulsante_ascolta.clicked.connect(self.ascolta)
        self.pulsante_stop = QPushButton("Stop")
        self.pulsante_stop.clicked.connect(self.stop)
        self.pulsante_salva = QPushButton("Salva come... (WAV o MP3)")
        self.pulsante_salva.clicked.connect(self.salva_come)
        self.pulsante_riusa = QPushButton("Riusa i parametri")
        self.pulsante_riusa.clicked.connect(self.riusa_parametri)
        self.pulsante_cartella = QPushButton("Apri la cartella Brani")
        self.pulsante_cartella.clicked.connect(self.apri_cartella)
        for pulsante in (self.pulsante_ascolta, self.pulsante_stop, self.pulsante_salva,
                         self.pulsante_riusa, self.pulsante_cartella):
            riga_pulsanti.addWidget(pulsante)
        destra.addLayout(riga_pulsanti)

        riga_lettore = QHBoxLayout()
        self.cursore = QSlider(Qt.Horizontal)
        self.cursore.setRange(0, 0)
        self.cursore.sliderReleased.connect(self.cursore_rilasciato)
        self.etichetta_tempo = QLabel("0:00 / 0:00")
        riga_lettore.addWidget(self.cursore, 1)
        riga_lettore.addWidget(self.etichetta_tempo)
        destra.addLayout(riga_lettore)

        destra.addWidget(QLabel("Registro dettagliato:"))
        self.registro = QPlainTextEdit()
        self.registro.setReadOnly(True)
        self.registro.setMaximumBlockCount(5000)
        if WINDOWS:
            fisso = QFont("Consolas", 10)
        else:
            fisso = QFontDatabase.systemFont(QFontDatabase.FixedFont)
            fisso.setPointSize(10)
        self.registro.setFont(fisso)
        destra.addWidget(self.registro, 3)

        # ---- in basso, a tutta larghezza: stato ----
        # Barra in millesimi (0-1000) per avere la percentuale con un decimale. Lo stile Fusion
        # (impostato in main) garantisce che il testo sia sempre visibile sulla barra.
        self.barra = QProgressBar()
        self.barra.setRange(0, 1000)
        self.barra.setValue(0)
        self.barra.setTextVisible(True)
        self.barra.setAlignment(Qt.AlignCenter)
        self.barra.setFormat("0.0 %")
        self.barra.setMinimumHeight(26)
        verticale.addWidget(self.barra)

        self.etichetta_stato = QLabel("Avvio...")
        self.etichetta_stato.setWordWrap(True)
        verticale.addWidget(self.etichetta_stato)

        self.etichetta_memoria = QLabel()
        verticale.addWidget(self.etichetta_memoria)

        self.abilita_comandi(False)
        self.selezione_cambiata()

    # ---------------- stato dei comandi ----------------
    # Durante caricamento e generazione i comandi che avvierebbero altro lavoro sono
    # disabilitati: il Motore fa una cosa alla volta.
    def abilita_comandi(self, attivi):
        self.pulsante_genera.setEnabled(attivi)
        self.combo_modello.setEnabled(attivi)

    def selezione_cambiata(self):
        selezionato = self.brano_selezionato() is not None
        for pulsante in (self.pulsante_ascolta, self.pulsante_salva, self.pulsante_riusa):
            pulsante.setEnabled(selezionato)

    def brano_selezionato(self):
        righe = self.tabella.selectionModel().selectedRows() if self.tabella.selectionModel() else []
        if not righe:
            return None
        return self.brani[righe[0].row()]

    # ---------------- stato e avanzamento ----------------
    # Ricevuto dal Motore: aggiorna barra e riga di stato.
    @Slot(int, str)
    def aggiorna_progresso(self, permille, testo):
        self.barra.setValue(permille)
        self.barra.setFormat(f"{permille / 10:.1f} %")
        self.etichetta_stato.setText(testo)

    @Slot(str)
    def cambia_fase(self, testo):
        self.fase_testo = testo
        self.fase_t0 = time.time()

    # ---------------- modello ----------------
    def modello_scelto(self, indice):
        nome = self.combo_modello.itemData(indice)
        if nome != self.modello_caricato:
            self.carica_modello(nome)

    def carica_modello(self, nome):
        self.occupato = True
        self.abilita_comandi(False)
        self.barra.setValue(0)
        self.scrivi_log(f"=== Preparazione del modello {nome} ===")
        self.richiesta_carica.emit(nome)

    # Ricevuto dal Motore a fine caricamento. Imposta i limiti dei campi in base al
    # modello e alla scheda: passi (Turbo 1-20, altri 1-200), durata e versioni massime.
    @Slot(bool, str, dict)
    def fine_caricamento(self, ok, errore, info):
        self.occupato = False
        self.fase_testo = ""
        if not ok:
            self.barra.setValue(0)
            self.barra.setFormat("ERRORE")
            self.etichetta_stato.setText("Caricamento non riuscito: il messaggio completo è nel registro.")
            self.scrivi_log("ERRORE:\n" + errore)
            self._mostra_modello(self.modello_caricato)
            self.pulsante_genera.setEnabled(bool(self.modello_caricato))
            self.combo_modello.setEnabled(True)
            return
        self.modello_caricato = info["modello"]
        self._mostra_modello(self.modello_caricato)
        turbo = "turbo" in self.modello_caricato
        self.spin_passi.setRange(1, 20 if turbo else 200)
        self.spin_passi.setValue(8 if turbo else 50)
        self.spin_durata.setMaximum(info["durata_max"])
        self.spin_versioni.setMaximum(max(1, info["versioni_max"]))
        self.check_lm.setEnabled(info["lm"])
        if not info["lm"]:
            self.check_lm.setChecked(False)
        self.barra.setValue(1000)
        self.barra.setFormat("100.0 %")
        self.etichetta_stato.setText(f"Pronto. Modello in uso: {self.modello_caricato}, "
                                     f"modello linguistico {'caricato' if info['lm'] else 'non caricato'}.")
        self.abilita_comandi(True)

    def _mostra_modello(self, nome):
        for i in range(self.combo_modello.count()):
            if self.combo_modello.itemData(i) == nome:
                self.combo_modello.setCurrentIndex(i)
                return

    # ---------------- generazione ----------------
    # Pulsante GENERA: controlla i campi, costruisce il dizionario dei parametri e lo
    # manda al Motore. Limiti dei campi da ACE-Step: stile 512 caratteri, testo 4096.
    def genera(self):
        stile = self.campo_stile.toPlainText().strip()
        if not stile:
            QMessageBox.warning(self, "Stile mancante", "Scrivi nel campo Stile che tipo di musica vuoi.")
            return
        if len(stile) > 512:
            QMessageBox.warning(self, "Stile troppo lungo", "Il campo Stile accetta al massimo 512 caratteri.")
            return
        testo = self.campo_testo.toPlainText()
        if len(testo) > 4096:
            QMessageBox.warning(self, "Testo troppo lungo", "Il campo Testo accetta al massimo 4096 caratteri.")
            return
        durata = self.spin_durata.value()
        if 0 < durata < 10:
            durata = 10
        p = {
            "stile": stile,
            "testo": testo,
            "lingua": self.combo_lingua.currentData(),
            "durata": durata,
            "bpm": self.spin_bpm.value() if self.spin_bpm.value() >= 30 else 0,
            "tonalita": self.combo_tonalita.currentData(),
            "metrica": self.combo_metrica.currentData(),
            "passi": self.spin_passi.value(),
            "seme": self.spin_seme.value(),
            "versioni": self.spin_versioni.value(),
            "usa_lm": self.check_lm.isChecked(),
        }
        self.occupato = True
        self.abilita_comandi(False)
        self.barra.setValue(0)
        self.scrivi_log("=== Generazione ===")
        self.richiesta_genera.emit(p)

    # Ricevuto dal Motore a fine generazione: aggiunge i brani alla tabella e seleziona
    # il primo, pronto per l'ascolto.
    @Slot(bool, str, list)
    def fine_generazione(self, ok, messaggio, brani):
        self.occupato = False
        self.abilita_comandi(True)
        if not ok:
            self.barra.setValue(0)
            self.barra.setFormat("ERRORE")
            self.etichetta_stato.setText("Generazione non riuscita: il messaggio completo è nel registro.")
            self.scrivi_log("ERRORE:\n" + messaggio)
            return
        self.barra.setValue(1000)
        self.barra.setFormat("100.0 %")
        self.etichetta_stato.setText(messaggio)
        self.scrivi_log(messaggio)
        for brano in brani:
            self.aggiungi_riga(brano)
        if brani:
            self.tabella.selectRow(self.tabella.rowCount() - len(brani))

    def aggiungi_riga(self, brano):
        self.brani.append(brano)
        r = self.tabella.rowCount()
        self.tabella.insertRow(r)
        valori = [
            brano["ora"],
            brano["modello"].replace("acestep-v15-", ""),
            formato_secondi(brano["durata"]),
            str(brano["seme"]),
            str(brano["bpm"]),
            str(brano.get("metrica", "")),
            testo_tonalita(str(brano["tonalita"])),
            brano["parametri"]["stile"].replace("\n", " "),
        ]
        for c, valore in enumerate(valori):
            elemento = QTableWidgetItem(valore)
            elemento.setToolTip(valore)
            self.tabella.setItem(r, c, elemento)
        self.scrivi_log(f"Salvato: {brano['file']} ({formato_secondi(brano['durata'])}, seme {brano['seme']})")

    # ---------------- ascolto e salvataggio ----------------
    # LETTORE AUDIO
    def ascolta(self):
        brano = self.brano_selezionato()
        if brano is None:
            return
        try:
            self.audio_dati, self.audio_sr = soundfile.read(brano["file"], dtype="float32")
        except Exception as e:
            QMessageBox.critical(self, "Errore", f"Lettura del brano non riuscita:\n{e}")
            return
        self.cursore.setRange(0, int(len(self.audio_dati) / self.audio_sr * 1000))
        self._suona_da(0.0)

    def _suona_da(self, secondi):
        sounddevice.stop()
        if self.audio_dati is None:
            return
        campione = int(secondi * self.audio_sr)
        if campione >= len(self.audio_dati):
            self.audio_avvio = None
            return
        sounddevice.play(self.audio_dati[campione:], self.audio_sr)
        self.audio_inizio = secondi
        self.audio_avvio = time.monotonic()

    def stop(self):
        sounddevice.stop()
        self.audio_avvio = None
        self.audio_inizio = 0.0

    def cursore_rilasciato(self):
        if self.audio_dati is not None:
            self._suona_da(self.cursore.value() / 1000)

    def aggiorna_lettore(self):
        if self.audio_dati is None:
            return
        totale = len(self.audio_dati) / self.audio_sr
        if self.audio_avvio is not None:
            posizione = self.audio_inizio + time.monotonic() - self.audio_avvio
            if posizione >= totale:
                self.audio_avvio = None
                self.audio_inizio = 0.0
                posizione = totale
        else:
            posizione = self.audio_inizio
        if not self.cursore.isSliderDown():
            self.cursore.setValue(int(posizione * 1000))
        self.etichetta_tempo.setText(f"{formato_secondi(posizione)} / {formato_secondi(totale)}")

    # Esportazione: WAV = copia esatta del file (già PCM 16 bit); MP3 = conversione con
    # soundfile (libsndfile), senza programmi esterni.
    def salva_come(self):
        brano = self.brano_selezionato()
        if brano is None:
            return
        proposta = os.path.join(CARTELLA_BRANI, os.path.splitext(os.path.basename(brano["file"]))[0])
        percorso, filtro = QFileDialog.getSaveFileName(self, "Salva il brano", proposta,
                                                       "MP3 (*.mp3);;WAV (*.wav)")
        if not percorso:
            return
        mp3 = filtro.startswith("MP3")
        estensione = ".mp3" if mp3 else ".wav"
        if not percorso.lower().endswith(estensione):
            percorso += estensione
        try:
            if mp3:
                dati, sr = soundfile.read(brano["file"], dtype="float32")
                soundfile.write(percorso, dati, sr, format="MP3")
            else:
                shutil.copyfile(brano["file"], percorso)   # il WAV è già PCM 16 bit: copia esatta
            self.scrivi_log(f"Esportato: {percorso} ({mb(os.path.getsize(percorso))})")
        except Exception as e:
            QMessageBox.critical(self, "Errore", f"Salvataggio non riuscito:\n{e}")

    # Rimette nei campi tutti i parametri del brano selezionato, seme compreso: serve per
    # rigenerare lo stesso brano o fare piccole variazioni.
    def riusa_parametri(self):
        brano = self.brano_selezionato()
        if brano is None:
            return
        p = brano["parametri"]
        self.campo_stile.setPlainText(p["stile"])
        self.campo_testo.setPlainText(p["testo"])
        self._seleziona_dato(self.combo_lingua, p["lingua"])
        self._seleziona_dato(self.combo_tonalita, p["tonalita"])
        self._seleziona_dato(self.combo_metrica, p.get("metrica", ""))
        self.spin_durata.setValue(p["durata"])
        self.spin_bpm.setValue(p["bpm"] if p["bpm"] >= 30 else 29)
        self.spin_passi.setValue(p["passi"])
        self.spin_seme.setValue(int(brano["seme"]) if brano["seme"] is not None else -1)
        self.check_lm.setChecked(p["usa_lm"] and self.check_lm.isEnabled())
        self.scrivi_log("Parametri ricaricati dal brano selezionato (seme compreso).")

    @staticmethod
    def _seleziona_dato(combo, dato):
        for i in range(combo.count()):
            if combo.itemData(i) == dato:
                combo.setCurrentIndex(i)
                return

    def apri_cartella(self):
        os.makedirs(CARTELLA_BRANI, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(CARTELLA_BRANI))

    # ---------------- varie ----------------
    # Registro: ogni riga con l'ora al secondo; i testi con caratteri rovinati vengono
    # riparati; i testi su più righe diventano più righe, ciascuna con l'ora.
    @Slot(str)
    def scrivi_log(self, testo):
        ora = datetime.datetime.now().strftime("%H:%M:%S")
        for riga in ripara_testo(testo).splitlines() or [""]:
            self.registro.appendPlainText(f"{ora}  {riga}")

    def aggiorna_memoria(self):
        self.etichetta_memoria.setText(stato_memoria())
        # Durante una fase di durata sconosciuta mostro il tempo trascorso
        if self.fase_testo:
            self.etichetta_stato.setText(f"{self.fase_testo}  |  in corso da {time.time() - self.fase_t0:.0f} s")

    def informazioni(self):
        QMessageBox.about(self, "Informazioni sul programma",
                          f"Generatore di musica IA {VERSIONE}\n\n"
                          "Programma: LTZ\n"
                          "Motore: ACE-Step 1.5 (ACE Studio e StepFun)\n\n"
                          f"Cartella dei modelli: {CARTELLA_MODELLI}\n"
                          f"Cartella dei brani: {CARTELLA_BRANI}")

    # Chiusura: se c'è lavoro in corso chiede conferma, poi ferma i download (evento
    # annulla), la riproduzione e il thread di lavoro.
    def closeEvent(self, evento):
        if self.occupato:
            risposta = QMessageBox.question(
                self, "Lavoro in corso",
                "Il programma sta ancora scaricando, caricando o generando.\nVuoi chiuderlo lo stesso?")
            if risposta != QMessageBox.Yes:
                evento.ignore()
                return
        self.motore.annulla.set()
        sounddevice.stop()
        self.thread_motore.quit()
        self.thread_motore.wait(2000)
        evento.accept()


# =============================================================================
#  AVVIO DELL'APPLICAZIONE
#  freeze_support(): necessario negli eseguibili PyInstaller su Windows.
#  QApplication.instance(): riusa l'applicazione se esiste già (succede in Thonny).
#  Carattere a 11 punti per la leggibilità sul monitor 4K.
# =============================================================================
def main():
    multiprocessing.freeze_support()
    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyle("Fusion")     # con questo stile il testo della barra è sempre visibile
    carattere = QFont(app.font())
    carattere.setPointSize(11)
    app.setFont(carattere)
    finestra = Finestra()
    finestra.show()
    app.exec()


if __name__ == "__main__":
    main()
