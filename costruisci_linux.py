# costruisci_linux.py - LTZ
# Costruisce su Linux (Mint 22 e derivate di Debian/Ubuntu) la cartella portabile del
# Generatore di musica IA, con la stessa struttura della versione Windows:
#
#   MusicaIA/
#     MusicaIA                lanciatore (doppio clic, oppure voce nel menu)
#     musica_ia.pyc           il programma, in bytecode
#     ACE-Step-1.5/
#       acestep/ ...          codice di ACE-Step (stessa revisione del pacchetto Windows)
#       python/               Python 3.11 portatile con PyTorch, CUDA, Qt e le altre librerie
#       checkpoints/          modelli (li scarica il programma al primo avvio)
#     Brani/
#
# Uso: mettere questo file e musica_ia.py nella stessa cartella (es. ~/Musica),
# aprire questo file con Thonny e premere Esegui. Va bene il Python di sistema:
# lo script usa solo la libreria standard. Si può rieseguire: le fasi già fatte vengono saltate.

import ctypes.util
import hashlib
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.request

# ---------------------------------------------------------------------------
# Versioni fisse (stesse librerie del pacchetto Windows dove possibile)
# ---------------------------------------------------------------------------
PYTHON_URL = ("https://github.com/astral-sh/python-build-standalone/releases/download/20261215/"
              "cpython-3.11.18%2B20261215-x86_64-unknown-linux-gnu-install_only.tar.gz")
PYTHON_SHA256 = "ef9f5f57239a37e2b2cb0d8b46224e0d42726a6cf052eb66031674138bc35388"

# Revisione di ACE-Step 1.5 del 17/02/2026: è quella del pacchetto Windows
ACESTEP_REVISIONE = "294256d936caa1e9bfbd75cc3a70ecea5beee60c"
ACESTEP_URL = f"https://codeload.github.com/ace-step/ACE-Step-1.5/tar.gz/{ACESTEP_REVISIONE}"

# Flash-attention precompilato per PyTorch 2.10, CUDA 12.8, Python 3.11 (lo indica ACE-Step)
FLASH_ATTN_URL = ("https://github.com/mjun0812/flash-attention-prebuild-wheels/releases/download/"
                  "v0.7.12/flash_attn-2.8.3+cu128torch2.10-cp311-cp311-linux_x86_64.whl")

# Su Linux ACE-Step usa PyTorch 2.10 con CUDA 12.8 (quello di PyPI è già per CUDA 12.8)
LIBRERIE = [
    "torch==2.10.0", "torchvision==0.25.0", "torchaudio==2.10.0",
    "transformers==4.57.6", "diffusers==0.36.0", "accelerate==1.12.0", "safetensors==0.7.0",
    "huggingface_hub==0.36.1", "tokenizers==0.22.2", "torchao==0.15.0", "torchcodec==0.10.0",
    "gradio==6.2.0", "matplotlib>=3.7.5", "scipy>=1.10.1", "soundfile==0.13.1", "loguru==0.7.3",
    "einops==0.8.2", "fastapi>=0.110.0", "diskcache", "uvicorn[standard]>=0.27.0", "numba==0.63.1",
    "vector-quantize-pytorch==1.27.20", "toml", "modelscope==1.34.0", "peft==0.18.1",
    "lycoris-lora==3.4.0", "lightning==2.6.1", "tensorboard>=2.20.0", "typer-slim>=0.21.1",
    "triton", "xxhash", "psutil", "requests", "pyyaml",
    "PySide6-Essentials==6.12.1", "sounddevice==0.5.6",
    f"flash-attn @ {FLASH_ATTN_URL}",
]

DRIVER_MINIMO = 570          # CUDA 12.8 richiede il driver NVIDIA 570 o successivo
SPAZIO_MINIMO_GB = 25        # librerie (~10 GB) + cache dei download + modelli (~8 GB)

# Pacchetti di sistema: (nome del pacchetto, controllo, a cosa serve)
PACCHETTI_SISTEMA = [
    ("libportaudio2", lambda: ctypes.util.find_library("portaudio"), "ascolto dei brani (sounddevice)"),
    ("gcc", lambda: shutil.which("gcc"), "compilazione dei calcoli per la scheda video (Triton)"),
    ("libxcb-cursor0", lambda: ctypes.util.find_library("xcb-cursor"), "finestre Qt 6 su X11"),
]

# ---------------------------------------------------------------------------
CARTELLA = os.path.dirname(os.path.abspath(__file__))
PRODOTTO = os.path.join(CARTELLA, "MusicaIA")
ACESTEP = os.path.join(PRODOTTO, "ACE-Step-1.5")
CARTELLA_PYTHON = os.path.join(ACESTEP, "python")
PYTHON = os.path.join(CARTELLA_PYTHON, "bin", "python3")
SORGENTE = os.path.join(CARTELLA, "musica_ia.py")
DOWNLOAD = os.path.join(CARTELLA, "download_costruzione")      # si può cancellare alla fine
CACHE_PIP = os.path.join(DOWNLOAD, "cache_pip")

T0 = time.time()


def titolo(testo):
    print(f"\n=== {testo} ===  ({time.time() - T0:.0f} s dall'inizio)", flush=True)


def errore(testo):
    print(f"\nERRORE: {testo}", flush=True)
    print("La costruzione si è fermata. Dopo aver rimediato, riesegui lo script: "
          "le fasi già completate vengono saltate.", flush=True)
    sys.exit(1)


def mb(byte):
    return f"{byte / 1024**2:,.1f} MB".replace(",", ".")


def gb(byte):
    return f"{byte / 1024**3:.2f} GB"


def dimensione_cartella(percorso):
    totale, file = 0, 0
    for radice, _, nomi in os.walk(percorso):
        for nome in nomi:
            p = os.path.join(radice, nome)
            if not os.path.islink(p):
                totale += os.path.getsize(p)
                file += 1
    return totale, file


def scarica(url, destinazione, sha256=None):
    """Scarica un file mostrando MB, velocità e percentuale; verifica lo SHA-256 se indicato."""
    # Un file completo ha già il nome definitivo (durante il download si chiama .parziale)
    if os.path.isfile(destinazione):
        if not sha256:
            print(f"Già scaricato: {destinazione} ({mb(os.path.getsize(destinazione))})")
            return
        if _sha256(destinazione) == sha256:
            print(f"Già scaricato e verificato: {destinazione}")
            return
    os.makedirs(os.path.dirname(destinazione), exist_ok=True)
    print(f"Scarico {url}")
    parziale = destinazione + ".parziale"
    richiesta = urllib.request.Request(url, headers={"User-Agent": "MusicaIA-costruzione"})
    with urllib.request.urlopen(richiesta, timeout=60) as r, open(parziale, "wb") as f:
        totale = int(r.headers.get("Content-Length") or 0)
        fatti, t0, prossimo = 0, time.time(), 0.0
        while True:
            dati = r.read(1024 * 1024)
            if not dati:
                break
            f.write(dati)
            fatti += len(dati)
            trascorso = max(time.time() - t0, 0.001)
            if time.time() >= prossimo:
                quota = f" su {mb(totale)} ({fatti / totale * 100:.0f} %)" if totale else ""
                print(f"   {mb(fatti)}{quota}, {fatti / trascorso / 1024**2:.1f} MB/s", flush=True)
                prossimo = time.time() + 2
    print(f"   completato: {mb(fatti)} in {time.time() - t0:.1f} s")
    if sha256:
        calcolato = _sha256(parziale)
        if calcolato != sha256:
            os.remove(parziale)
            errore(f"SHA-256 sbagliato per {os.path.basename(destinazione)}:\n"
                   f"   atteso    {sha256}\n   calcolato {calcolato}")
        print("   SHA-256 verificato.")
    os.replace(parziale, destinazione)


def _sha256(percorso):
    h = hashlib.sha256()
    with open(percorso, "rb") as f:
        for dati in iter(lambda: f.read(16 * 1024 * 1024), b""):
            h.update(dati)
    return h.hexdigest()


def esegui(argomenti, filtra_pip=False, **opzioni):
    """Esegue un comando e mostra l'uscita riga per riga.

    Con filtra_pip le righe 'Progress X of Y' di pip vengono riassunte: una riga ogni 10 %
    di ciascun file, con MB e velocità."""
    print(">", " ".join(argomenti), flush=True)
    processo = subprocess.Popen(argomenti, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, encoding="utf-8", errors="replace", **opzioni)
    file_t0, soglia = time.time(), 0.0
    for riga in processo.stdout:
        if filtra_pip:
            m = re.match(r"Progress (\d+) of (\d+)", riga.strip())
            if m:
                fatti, totale = int(m.group(1)), int(m.group(2))
                if fatti == 0:
                    file_t0, soglia = time.time(), 0.1
                    continue
                if totale and (fatti / totale >= soglia or fatti == totale):
                    velocita = fatti / max(time.time() - file_t0, 0.001) / 1024**2
                    print(f"      {mb(fatti)} su {mb(totale)} ({fatti / totale * 100:.0f} %), "
                          f"{velocita:.1f} MB/s", flush=True)
                    while soglia <= fatti / totale:
                        soglia += 0.1
                continue
        print(riga, end="", flush=True)
    processo.wait()
    return processo.returncode


def _leggi(percorso):
    try:
        with open(percorso, "rb") as f:
            return f.read()
    except Exception:
        return None


def _comando(argomenti):
    try:
        r = subprocess.run(argomenti, capture_output=True, text=True, timeout=20)
        return r.returncode, (r.stdout + r.stderr).strip()
    except Exception as e:
        return -1, f"{type(e).__name__}: {e}"


def diagnosi_driver(percorso_smi, uscita_smi):
    """nvidia-smi non dà la scheda: misura lo stato del driver e indica la causa."""
    print("\nnvidia-smi non restituisce la scheda video. Diagnosi del driver NVIDIA:")
    print(f"   nvidia-smi: {percorso_smi or 'NON INSTALLATO (nessun file nvidia-smi nel PATH)'}")
    if uscita_smi:
        print("   risposta di nvidia-smi:")
        for riga in uscita_smi.splitlines():
            print(f"      {riga}")

    # Pacchetti del driver installati
    _, pacchetti = _comando(["dpkg-query", "-W", "-f=${Package} ${Version} ${Status}\\n",
                             "nvidia-driver-*", "nvidia-utils-*", "nvidia-dkms-*",
                             "linux-modules-nvidia-*"])
    installati = [r for r in pacchetti.splitlines() if "install ok installed" in r]
    print("   pacchetti NVIDIA installati:")
    for r in installati or ["nessuno"]:
        print(f"      {r.replace(' install ok installed', '')}")

    # Modulo del kernel: esiste per il kernel in uso? è caricato?
    kernel = platform.release()
    codice, info = _comando(["modinfo", "-F", "filename", "nvidia"])
    modulo_presente = codice == 0 and info.strip() != ""
    _, versione_mod = _comando(["modinfo", "-F", "version", "nvidia"])
    print(f"   kernel in uso: {kernel}")
    print(f"   modulo nvidia per questo kernel: "
          f"{info.strip() + ' (versione ' + versione_mod.strip() + ')' if modulo_presente else 'NON PRESENTE'}")
    moduli = (_leggi("/proc/modules") or b"").decode(errors="replace")
    caricati = [r.split()[0] for r in moduli.splitlines() if r.split()[0] in
                ("nvidia", "nvidia_drm", "nvidia_modeset", "nvidia_uvm", "nouveau")]
    print(f"   moduli caricati ora: {', '.join(caricati) or 'nessun modulo nvidia o nouveau'}")
    versione_proc = _leggi("/proc/driver/nvidia/version")
    if versione_proc:
        print(f"   /proc/driver/nvidia/version: {versione_proc.decode(errors='replace').splitlines()[0]}")

    # Secure Boot (variabile EFI leggibile senza permessi di amministratore)
    sb = _leggi("/sys/firmware/efi/efivars/SecureBoot-8be4df61-93ca-11d2-aa0d-e98c0331c4b6")
    if sb is None:
        secure_boot = None
        print("   Secure Boot: non determinabile (avvio non UEFI o variabile non leggibile)")
    else:
        secure_boot = sb[-1] == 1
        print(f"   Secure Boot: {'ATTIVO' if secure_boot else 'disattivo'}")
    _, mok = _comando(["mokutil", "--list-enrolled"])
    if secure_boot:
        print(f"   chiavi MOK registrate: {'sì' if 'Subject' in mok else 'nessuna trovata'}")

    # Conclusione
    print()
    if not installati:
        causa = ("nessun pacchetto del driver NVIDIA risulta installato.\n"
                 "Rimedio: menu di Mint > Gestore driver, scegliere il driver NVIDIA, premere "
                 "'Applica modifiche' e riavviare il PC.")
    elif not modulo_presente:
        causa = (f"il driver è installato, ma il suo modulo non esiste per il kernel in uso ({kernel}).\n"
                 "Succede quando il driver è stato compilato per un altro kernel o la compilazione è fallita.\n"
                 "Rimedio: menu di Mint > Gestore driver, reinstallare il driver, poi riavviare il PC.")
    elif "nvidia" not in caricati and secure_boot:
        causa = ("il modulo nvidia esiste ma non è caricato e Secure Boot è ATTIVO: il kernel rifiuta "
                 "il modulo perché la sua firma non è registrata.\n"
                 "Rimedio A: al riavvio, nella schermata blu 'MOK management' scegliere 'Enroll MOK' e "
                 "inserire la password impostata durante l'installazione del driver.\n"
                 "Rimedio B: disattivare Secure Boot nelle impostazioni UEFI (BIOS) della scheda madre.")
    elif "nvidia" not in caricati:
        causa = ("il modulo nvidia esiste ma non è caricato"
                 f"{' (è caricato nouveau, il driver libero)' if 'nouveau' in caricati else ''}.\n"
                 "Di solito il PC non è stato riavviato dopo l'installazione del driver.\n"
                 "Rimedio: riavviare il PC. Se dopo il riavvio la diagnosi è uguale, mandami questo registro.")
    elif not percorso_smi:
        causa = ("il driver è caricato, ma manca il programma nvidia-smi.\n"
                 "Rimedio: installare il pacchetto nvidia-utils della stessa serie del driver.")
    else:
        causa = ("il driver è caricato ma nvidia-smi risponde con un errore (vedi sopra).\n"
                 "Mandami questo registro.")
    errore("driver NVIDIA non utilizzabile: " + causa)


# ---------------------------------------------------------------------------
def fase_controlli():
    titolo("1. Controllo del sistema")
    try:
        nome = platform.freedesktop_os_release().get("PRETTY_NAME", "Linux")
    except Exception:
        nome = "Linux"
    print(f"Sistema: {nome}, kernel {platform.release()}, glibc {platform.libc_ver()[1]}, "
          f"processore {platform.machine()}")
    print(f"Python che esegue questo script: {sys.executable} ({sys.version.split()[0]})")
    if not sys.platform.startswith("linux") or platform.machine() != "x86_64":
        errore("questo script è per Linux su processori x86_64.")

    # Thonny installato come Flatpak gira in un ambiente chiuso (sandbox): non vede il driver
    # NVIDIA, i pacchetti di Mint né pkexec, e il Python portatile girerebbe con le librerie
    # del Flatpak invece di quelle di Mint. In quel caso rilancio lo script fuori dalla sandbox,
    # se il Flatpak lo permette; altrimenti mi fermo e lo spiego.
    if os.path.exists("/.flatpak-info") or os.environ.get("FLATPAK_ID"):
        print(f"\nQuesto script è stato avviato dentro un Flatpak ({os.environ.get('FLATPAK_ID', 'sconosciuto')}).")
        codice, _ = _comando(["flatpak-spawn", "--host", "true"])
        if codice == 0:
            print("Rilancio lo script direttamente in Linux Mint con /usr/bin/python3 (flatpak-spawn --host).\n")
            codice = esegui(["flatpak-spawn", "--host", "/usr/bin/python3", "-u", os.path.abspath(__file__)])
            sys.exit(codice)
        errore("Thonny è installato come Flatpak e da lì lo script non può vedere il driver NVIDIA "
               "né installare pacchetti di Mint.\n"
               "Il Flatpak di Thonny non permette di uscire dalla sua sandbox.\n"
               "Rimedio: installare Thonny dal Gestore applicazioni scegliendo la versione dei "
               "pacchetti di Mint, non quella di Flathub, e aprire questo script con quella.")

    # Scheda video e driver
    righe = []
    uscita_smi = ""
    percorso_smi = shutil.which("nvidia-smi")
    if percorso_smi:
        try:
            r = subprocess.run([percorso_smi, "--query-gpu=name,driver_version,memory.total",
                                "--format=csv,noheader"], capture_output=True, text=True, timeout=20)
            uscita_smi = f"codice {r.returncode}\n{r.stdout}{r.stderr}".strip()
            if r.returncode == 0:
                righe = r.stdout.strip().splitlines()
        except Exception as e:
            uscita_smi = f"{type(e).__name__}: {e}"
    if not righe:
        diagnosi_driver(percorso_smi, uscita_smi)
    scheda, driver, memoria = [x.strip() for x in righe[0].split(",")]
    print(f"Scheda video: {scheda}, {memoria}, driver NVIDIA {driver}")
    if int(driver.split(".")[0]) < DRIVER_MINIMO:
        errore(f"il driver NVIDIA {driver} è troppo vecchio: CUDA 12.8 richiede la serie "
               f"{DRIVER_MINIMO} o successiva.\nRimedio: menu di Mint > Gestore driver, poi riavvio del PC.")

    # Spazio su disco
    libero = shutil.disk_usage(CARTELLA).free
    print(f"Spazio libero nella cartella {CARTELLA}: {gb(libero)} (servono almeno {SPAZIO_MINIMO_GB} GB)")
    if libero < SPAZIO_MINIMO_GB * 1024**3:
        errore("spazio su disco insufficiente.")

    # Pacchetti di sistema
    mancanti = []
    for pacchetto, controllo, uso in PACCHETTI_SISTEMA:
        presente = controllo()
        print(f"Pacchetto {pacchetto:16s} ({uso}): {'presente, ' + str(presente) if presente else 'MANCANTE'}")
        if not presente:
            mancanti.append(pacchetto)
    if mancanti:
        print(f"\nInstallo i pacchetti mancanti: {' '.join(mancanti)}")
        print("Si apre la finestra di Mint che chiede la password di amministratore.")
        codice = esegui(["pkexec", "sh", "-c", "apt-get update && apt-get install -y " + " ".join(mancanti)])
        if codice != 0:
            errore(f"installazione dei pacchetti non riuscita (codice {codice}).\n"
                   f"Pacchetti da installare: {' '.join(mancanti)}")
        for pacchetto, controllo, _ in PACCHETTI_SISTEMA:
            if pacchetto in mancanti and not controllo():
                errore(f"il pacchetto {pacchetto} risulta ancora mancante dopo l'installazione.")
        print("Pacchetti di sistema installati.")
    ffmpeg = ctypes.util.find_library("avutil")
    print(f"Librerie FFmpeg (servono solo per leggere file audio esterni, non per generare): "
          f"{ffmpeg or 'non trovate'}")

    if not os.path.isfile(SORGENTE):
        errore(f"non trovo {SORGENTE}.\nIl file musica_ia.py deve stare nella stessa cartella di questo script.")


def fase_python():
    titolo("2. Python 3.11 portatile")
    if os.path.isfile(PYTHON):
        versione = subprocess.run([PYTHON, "--version"], capture_output=True, text=True).stdout.strip()
        print(f"Già presente: {PYTHON} ({versione})")
        return
    archivio = os.path.join(DOWNLOAD, "python-3.11.18-linux.tar.gz")
    scarica(PYTHON_URL, archivio, PYTHON_SHA256)
    os.makedirs(ACESTEP, exist_ok=True)
    print(f"Estraggo in {CARTELLA_PYTHON}")
    temporanea = os.path.join(ACESTEP, "_estrazione_python")
    shutil.rmtree(temporanea, ignore_errors=True)
    with tarfile.open(archivio) as tar:
        tar.extractall(temporanea, filter="tar") if hasattr(tarfile, "data_filter") else tar.extractall(temporanea)
    os.replace(os.path.join(temporanea, "python"), CARTELLA_PYTHON)
    shutil.rmtree(temporanea, ignore_errors=True)
    versione = subprocess.run([PYTHON, "--version"], capture_output=True, text=True).stdout.strip()
    dim, n = dimensione_cartella(CARTELLA_PYTHON)
    print(f"Pronto: {PYTHON} ({versione}), {n} file, {mb(dim)}")


def fase_acestep():
    titolo("3. Codice di ACE-Step 1.5")
    if os.path.isdir(os.path.join(ACESTEP, "acestep")):
        print(f"Già presente: {os.path.join(ACESTEP, 'acestep')}")
        return
    archivio = os.path.join(DOWNLOAD, f"ACE-Step-1.5-{ACESTEP_REVISIONE[:8]}.tar.gz")
    scarica(ACESTEP_URL, archivio)
    print(f"Estraggo in {ACESTEP} (revisione {ACESTEP_REVISIONE})")
    n = 0
    with tarfile.open(archivio) as tar:
        for membro in tar.getmembers():
            parti = membro.name.split("/", 1)          # tolgo la cartella principale dell'archivio
            if len(parti) < 2 or not parti[1]:
                continue
            membro.name = parti[1]
            if hasattr(tarfile, "data_filter"):
                tar.extract(membro, ACESTEP, filter="tar")
            else:
                tar.extract(membro, ACESTEP)
            n += 1
    print(f"Estratti {n} elementi.")
    if not os.path.isfile(os.path.join(ACESTEP, "acestep", "handler.py")):
        errore("l'archivio di ACE-Step non contiene acestep/handler.py.")


def fase_librerie():
    titolo("4. Librerie (PyTorch, CUDA, ACE-Step, Qt) nel Python portatile")
    print("Il download è di circa 4 GB; la cache dei download sta in", CACHE_PIP)
    nano_vllm = os.path.join(ACESTEP, "acestep", "third_parts", "nano-vllm")
    ambiente = dict(os.environ, PIP_CACHE_DIR=CACHE_PIP, PIP_DISABLE_PIP_VERSION_CHECK="1")
    argomenti = [PYTHON, "-m", "pip", "install", "--progress-bar", "raw", "--no-warn-script-location"]
    argomenti += LIBRERIE + [nano_vllm]
    codice = esegui(argomenti, filtra_pip=True, env=ambiente, cwd=CARTELLA)
    if codice != 0:
        errore(f"pip si è fermato con il codice {codice}. Il messaggio completo è qui sopra.")
    print("\nVersioni installate:")
    esegui([PYTHON, "-m", "pip", "list", "--format=freeze"], env=ambiente)


def fase_programma():
    titolo("5. Programma e lanciatore")
    pyc = os.path.join(PRODOTTO, "musica_ia.pyc")
    codice = esegui([PYTHON, "-c",
                     "import py_compile, sys; py_compile.compile(sys.argv[1], cfile=sys.argv[2], doraise=True)",
                     SORGENTE, pyc])
    if codice != 0:
        errore("compilazione di musica_ia.py non riuscita.")
    print(f"Bytecode: {pyc} ({os.path.getsize(pyc) / 1024:.0f} kB)")

    lanciatore = os.path.join(PRODOTTO, "MusicaIA")
    with open(lanciatore, "w", encoding="utf-8", newline="\n") as f:
        f.write("#!/bin/sh\n"
                "# Generatore di musica IA - LTZ\n"
                "# Avvia il programma con il Python portatile della cartella ACE-Step-1.5\n"
                "D=\"$(dirname \"$(readlink -f \"$0\")\")\"\n"
                "cd \"$D\"\n"
                "exec \"$D/ACE-Step-1.5/python/bin/python3\" \"$D/musica_ia.pyc\" \"$@\"\n")
    os.chmod(lanciatore, 0o755)
    print(f"Lanciatore: {lanciatore}")
    for nome in ("Brani", os.path.join("ACE-Step-1.5", "checkpoints")):
        os.makedirs(os.path.join(PRODOTTO, nome), exist_ok=True)

    # Voce nel menu di Mint (il programma la aggiorna a ogni avvio se la cartella viene spostata)
    cartella_menu = os.path.join(os.path.expanduser("~"), ".local", "share", "applications")
    os.makedirs(cartella_menu, exist_ok=True)
    voce = os.path.join(cartella_menu, "musica-ia.desktop")
    with open(voce, "w", encoding="utf-8") as f:
        f.write("[Desktop Entry]\nType=Application\nName=Generatore di musica IA\n"
                "Comment=Musica con voce da prompt con ACE-Step 1.5 - LTZ\n"
                f"Exec=\"{lanciatore}\"\nPath={PRODOTTO}\nIcon=audio-x-generic\n"
                "Terminal=false\nCategories=AudioVideo;Audio;\n")
    print(f"Voce di menu: {voce} (menu di Mint > Audio e video > Generatore di musica IA)")


def fase_prova():
    titolo("6. Prova delle librerie con la scheda video")
    prova = (
        "import sys, time\n"
        f"sys.path.insert(0, {ACESTEP!r})\n"
        "t = time.time()\n"
        "import torch\n"
        "print('PyTorch', torch.__version__, '- CUDA', torch.version.cuda, '- cuDNN', torch.backends.cudnn.version())\n"
        "print('CUDA disponibile:', torch.cuda.is_available())\n"
        "if torch.cuda.is_available():\n"
        "    print('Scheda:', torch.cuda.get_device_name(0))\n"
        "    x = torch.randn(2048, 2048, device='cuda', dtype=torch.bfloat16)\n"
        "    torch.cuda.synchronize(); t1 = time.time()\n"
        "    for _ in range(50): y = x @ x\n"
        "    torch.cuda.synchronize()\n"
        "    print(f'Prova di calcolo: 50 moltiplicazioni 2048x2048 bf16 in {time.time() - t1:.3f} s')\n"
        "import flash_attn; print('flash-attn', flash_attn.__version__)\n"
        "import triton; print('Triton', triton.__version__)\n"
        "import nanovllm; print('nano-vllm importato')\n"
        "import PySide6; print('PySide6', PySide6.__version__)\n"
        "import sounddevice as sd\n"
        "print('PortAudio', sd.get_portaudio_version()[1])\n"
        "try:\n"
        "    u = sd.query_devices(kind='output'); print('Uscita audio:', u['name'])\n"
        "except Exception as e:\n"
        "    print('ATTENZIONE: nessuna uscita audio predefinita:', e)\n"
        "import acestep.handler, acestep.inference, acestep.llm_inference\n"
        "print('ACE-Step importato')\n"
        "print(f'Importazioni in {time.time() - t:.1f} s')\n"
    )
    codice = esegui([PYTHON, "-c", prova], cwd=PRODOTTO)
    if codice != 0:
        errore("la prova delle librerie non è riuscita. Il messaggio completo è qui sopra.")


def fase_risultato():
    titolo("7. Risultato")
    dim, n = dimensione_cartella(PRODOTTO)
    print(f"Cartella del programma: {PRODOTTO}: {n} file, {gb(dim)}")
    dim_p, _ = dimensione_cartella(CARTELLA_PYTHON)
    print(f"   di cui Python e librerie: {gb(dim_p)}")
    if os.path.isdir(DOWNLOAD):
        dim_d, _ = dimensione_cartella(DOWNLOAD)
        print(f"Cartella dei download {DOWNLOAD}: {gb(dim_d)} (si può cancellare)")
    print(f"Tempo totale: {time.time() - T0:.0f} s")
    print(f"\nFATTO. Avvio: doppio clic su {os.path.join(PRODOTTO, 'MusicaIA')}, "
          "oppure menu di Mint > Audio e video > Generatore di musica IA.")


fase_controlli()
fase_python()
fase_acestep()
fase_librerie()
fase_programma()
fase_prova()
fase_risultato()
