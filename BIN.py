import subprocess
import threading
import time
import json
import os
import queue
import colorama
import psutil
from rich.console import Console

colorama.init()
console = Console()

# ---------------- CONFIG ----------------
NUM_GPUS = 2
TARGET_ADDRESSES = [
    "1PWo3JeB9jrGwfHDNpdGK54CRas7fsVzXU",
    "1JTK7s9YVYywfm5XUH7RNhHJH1LshCaRFR",
    "12VVRNPi4SJqUTsp6FmqDqY5sGosDtysn4",
    "1FWGcVDK3JGzCC3WtkYetULPszMaK2Jksv"
]
PROGRESS_FILE = r"C:\Users\colol\OneDrive\Escritorio\BTC\bi.json"
FOUND_KEY_FILE = r"C:\Users\colol\OneDrive\Escritorio\BTC\bi.txt"
LOG_FILE = r"C:\Users\colol\OneDrive\Escritorio\BTC\log.txt"
BITCRACK_PATH = r"C:\Users\colol\Desktop_App\bitcrackrandomiser\bitcrack\cuBitcrack.exe"

PUZZLE_START = int("0000000000000000000000000000000000000000000000349b6b84431a6c4ef1", 16)
PUZZLE_END   = int("00000000000000000000000000000000000000000000004c5ce114686a1336e07", 16)

AUTO_SAVE_INTERVAL = 20
SUBRANGE_STEP = 0x1000000
stop_event = threading.Event()

# ---------------- CREAR CARPETAS SI NO EXISTEN ----------------
for path in [PROGRESS_FILE, LOG_FILE, FOUND_KEY_FILE]:
    folder = os.path.dirname(path)
    if not os.path.exists(folder):
        os.makedirs(folder)

# ---------------- FUNCIONES ----------------
def save_progress(gpu_id, current):
    data = {}
    if os.path.exists(PROGRESS_FILE):
        with open(PROGRESS_FILE, "r") as f:
            try: data = json.load(f)
            except: data = {}
    data[str(gpu_id)] = f"{current:x}"
    with open(PROGRESS_FILE, "w") as f:
        json.dump(data, f)

def load_progress(gpu_id, default_start):
    if os.path.exists(PROGRESS_FILE):
        with open(PROGRESS_FILE, "r") as f:
            try:
                data = json.load(f)
                return int(data.get(str(gpu_id), f"{default_start:x}"), 16)
            except: return default_start
    return default_start

def log_event(message):
    timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
    with open(LOG_FILE, "a") as f:
        f.write(f"[{timestamp}] {message}\n")

# ---------------- DASHBOARD ----------------
def print_dashboard(gpu_progress, gpu_start, gpu_end, start_times):
    total_done = 0
    total_keys = 0
    total_remaining = 0
    total_speed = 0

    console.clear()
    console.rule("[bold red]Búsqueda de Claves Bitcoin[/bold red]")

    for i in range(NUM_GPUS):
        start = gpu_start[i]
        end = gpu_end[i]
        current = gpu_progress[i]
        done = current - start
        total = end - start
        percent = (done / total * 100) if total > 0 else 0
        elapsed = time.time() - start_times[i]
        speed = done / elapsed if elapsed > 0 else 0
        remaining = total - done
        total_done += done
        total_keys += total
        total_remaining += remaining
        total_speed += speed

        console.print(f"[GPU {i}] {percent:6.2f}% | Probad: {done:,} Rest: {remaining:,} | Speed: {int(speed):,} keys/s")

    total_eta = total_remaining / total_speed if total_speed > 0 else float('inf')
    h, m, s = (int(total_eta // 3600), int((total_eta % 3600)//60), int(total_eta % 60)) if total_eta != float('inf') else (0,0,0)
    total_eta_str = f"{h:02d}h {m:02d}m {s:02d}s" if total_eta != float('inf') else "N/A"

    cpu_percent = psutil.cpu_percent()
    ram_percent = psutil.virtual_memory().percent
    probabilidad = (total_done / total_keys * 100) if total_keys>0 else 0

    console.print(f"\n[bold yellow]Total probadas:[/bold yellow] {total_done:,} / {total_keys:,} | Restantes: {total_remaining:,} | Speed total: {int(total_speed):,} keys/s")
    console.print(f"[bold green]ETA total:[/bold green] {total_eta_str} | Probabilidad aproximada: {probabilidad:.20f}%")
    console.print(f"[bold cyan]CPU:[/bold cyan] {cpu_percent}% | [bold cyan]RAM:[/bold cyan] {ram_percent}%")
    console.rule()

# ---------------- AUTO SAVE ----------------
def auto_save_loop_safe(gpu_progress):
    while not stop_event.is_set():
        try:
            for i in range(NUM_GPUS):
                save_progress(i, gpu_progress[i])
        except Exception as e:
            print(f"[ERROR AUTO SAVE] {e}")
        time.sleep(AUTO_SAVE_INTERVAL)

def start_auto_save(gpu_progress):
    threading.Thread(target=auto_save_loop_safe, args=(gpu_progress,), daemon=True).start()

# ---------------- PROCESO GPU ----------------
def process_gpu_safe(gpu_id, start_hex, end_hex, gpu_progress):
    try:
        process_gpu(gpu_id, start_hex, end_hex, gpu_progress)
    except Exception as e:
        print(f"[ERROR GPU {gpu_id}] {e}")
        log_event(f"GPU {gpu_id} falló: {e}")

def process_gpu(gpu_id, start_hex, end_hex, gpu_progress):
    current = load_progress(gpu_id, start_hex)
    gpu_progress[gpu_id] = current
    step = SUBRANGE_STEP if end_hex >= start_hex else -SUBRANGE_STEP

    while (current <= end_hex if step>0 else current >= end_hex) and not stop_event.is_set():
        sub_end = min(current + step, end_hex) if step>0 else max(current + step, end_hex)
        key_hex = f"{current:0{len(f'{PUZZLE_END:x}')}x}"

        # Filtrado simple
        if key_hex.endswith("0000"):
            current += step
            gpu_progress[gpu_id] = current
            continue

        cmd = [
            BITCRACK_PATH,
            "--device", str(gpu_id),
            "--keyspace", f"{current:x}:{sub_end:x}",
            "--compression", "both"
        ]

        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        q = queue.Queue()

        def enqueue_output(out, queue):
            for line in iter(out.readline, ''):
                queue.put(line)
            out.close()

        threading.Thread(target=enqueue_output, args=(proc.stdout, q), daemon=True).start()

        while True:
            try:
                line = q.get_nowait()
            except queue.Empty:
                if proc.poll() is not None:
                    break
                time.sleep(0.01)
            else:
                if any(addr in line for addr in TARGET_ADDRESSES) or "FOUND" in line.upper():
                    with open(FOUND_KEY_FILE, "w") as f:
                        f.write(line.strip())
                    log_event(f"Clave encontrada GPU {gpu_id}: {line.strip()}")
                    stop_event.set()
                    proc.terminate()
                    break

        current = sub_end
        gpu_progress[gpu_id] = current
        proc.terminate()
        log_event(f"GPU {gpu_id} procesó subrango {current:x}-{sub_end:x}")

# ---------------- MAIN ----------------
def main(start_hex, end_hex):
    gpu_start = [start_hex + i*(end_hex-start_hex)//NUM_GPUS for i in range(NUM_GPUS)]
    gpu_end   = [start_hex + (i+1)*(end_hex-start_hex)//NUM_GPUS - 1 for i in range(NUM_GPUS)]
    gpu_progress = [load_progress(i, gpu_start[i]) for i in range(NUM_GPUS)]
    start_times = {i: time.time() for i in range(NUM_GPUS)}

    start_auto_save(gpu_progress)

    threads = []
    for i in range(NUM_GPUS):
        t = threading.Thread(target=process_gpu_safe, args=(i, gpu_start[i], gpu_end[i], gpu_progress))
        t.start()
        threads.append(t)

    while any(t.is_alive() for t in threads):
        print_dashboard(gpu_progress, gpu_start, gpu_end, start_times)
        time.sleep(1)

    for t in threads:
        t.join()

    print_dashboard(gpu_progress, gpu_start, gpu_end, start_times)
    console.print("[bold red]Búsqueda completada.[/bold red]")

# ---------------- EJECUTAR ----------------
if __name__ == "__main__":
    main(PUZZLE_START, PUZZLE_END)
