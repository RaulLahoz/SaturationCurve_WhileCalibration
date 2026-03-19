import ctypes as ct
import time
import os
import numpy as np
import pyvisa
from datetime import datetime
import TimeTagger
import threading

# -------- USER PARAMETERS --------
MODE = "CW"             # "CW" or "PW"
REP_RATE = int(10e6)

power_min = 0           # permille
power_max = 500         # permille
steps = 1000
delay = 0.2             # seconds between power steps

total_time = steps * delay
# ---------------------------------

# -------- FOLDER SETUP --------
today = datetime.now().strftime("%Y%m%d")
base_folder = os.path.join(today)
os.makedirs(base_folder, exist_ok=True)

time_str = datetime.now().strftime("%H%M%S")
measurement_folder = os.path.join(base_folder, f"SaturationCurve_{time_str}")
os.makedirs(measurement_folder, exist_ok=True)

# File paths
powermeter_file = os.path.join(measurement_folder, f"powermeter_{time_str}.txt")
ttbin_file = os.path.join(measurement_folder, f"timetagger_{time_str}.ttbin")

# -------- DLL SETUP --------
dll_dir = r"C:\ProgramData\Taiko PDL M1\API\Demos\Python"
os.add_dll_directory(dll_dir)
pdlm_lib = ct.WinDLL(os.path.join(dll_dir, "PDLM_Lib.dll"))

USB_idx = ct.c_int(-1)

def check(ret):
    if ret != 0:
        raise RuntimeError(f"PDLM error code {ret}")

# -------- LASER CONTROL --------
def set_laser_mode():
    if MODE == "CW":
        check(pdlm_lib.PDLM_SetLaserMode(USB_idx, 0))
    elif MODE == "PW":
        check(pdlm_lib.PDLM_SetLaserMode(USB_idx, 1))
        check(pdlm_lib.PDLM_SetFrequency(USB_idx, ct.c_uint(REP_RATE)))
    else:
        raise ValueError("MODE must be 'CW' or 'PW'")

def set_power(p):
    if MODE == "CW":
        check(pdlm_lib.PDLM_SetCwPowerPermille(USB_idx, ct.c_uint(p)))
    else:
        check(pdlm_lib.PDLM_SetPulsePowerPermille(USB_idx, ct.c_uint(p)))

def laser_off():
    try:
        if MODE == "CW":
            pdlm_lib.PDLM_SetCwPowerPermille(USB_idx, ct.c_uint(0))
        else:
            pdlm_lib.PDLM_SetPulsePowerPermille(USB_idx, ct.c_uint(0))
    except:
        print("Warning: could not turn laser off")

# -------- POWERMETER THREAD --------
def read_powermeter(stop_event):

    rm = pyvisa.ResourceManager()
    inst = rm.open_resource('USB0::0x1313::0x8078::P0018016::INSTR')

    start_time = time.time()

    with open(powermeter_file, "w") as f:
        f.write("time(s)\tmeasured_power(W)\tcorrected_power(W)\n")

        while not stop_event.is_set():
            try:
                t = time.time() - start_time
                measured_power = float(inst.query("MEAS:POW?"))
                corrected_power = 9 * measured_power

                f.write(f"{t}\t{measured_power}\t{corrected_power}\n")

            except:
                pass  # avoid blocking due to communication issues

# -------- MAIN --------
def main():

    global USB_idx

    # Search for laser device
    for i in range(8):
        buf = ct.create_string_buffer(1024)
        ret = pdlm_lib.PDLM_OpenGetSerNumAndClose(ct.c_int(i), buf)
        if ret == 0:
            USB_idx = ct.c_int(i)
            break

    if USB_idx.value < 0:
        print("No Taiko device found")
        return

    # Open device
    buf = ct.create_string_buffer(1024)
    check(pdlm_lib.PDLM_OpenDevice(USB_idx, buf))

    # Configure laser
    set_laser_mode()
    laser_off()
    time.sleep(0.2)

    # -------- TIMETAGGER --------
    tagger = TimeTagger.createTimeTagger()
    writer = TimeTagger.FileWriter(tagger, ttbin_file, channels=[3, 4, 6])

    # -------- POWERMETER THREAD --------
    stop_event = threading.Event()
    pm_thread = threading.Thread(target=read_powermeter, args=(stop_event,))

    try:
        print("Starting acquisition...")

        writer.start()
        pm_thread.start()

        powers = np.linspace(power_min, power_max, steps).astype(int)

        for p in powers:
            print(f"Power: {p/10:.1f}%")
            set_power(p)
            time.sleep(delay)

    except KeyboardInterrupt:
        print("Interrupted by user")

    finally:
        # Clean shutdown
        stop_event.set()
        pm_thread.join()

        writer.stop()

        laser_off()
        pdlm_lib.PDLM_CloseDevice(USB_idx)

        print("Measurement finished")
        print("Data saved in:", measurement_folder)

if __name__ == "__main__":
    main()