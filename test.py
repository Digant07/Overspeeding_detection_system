import cv2

def find_droidcam():
    """Scan all camera indices and return DroidCam index (skips index 0 = laptop webcam)"""
    print("Scanning for cameras...")
    available = []

    for i in range(6):
        cap = cv2.VideoCapture(i, cv2.CAP_DSHOW)
        if cap.isOpened():
            ret, _ = cap.read()
            if ret:
                print(f"  [✓] Camera found at index {i} {'(laptop default)' if i == 0 else '(possible DroidCam)'}")
                available.append(i)
        cap.release()

    return available


def start_droidcam(index=1):
    """Open DroidCam feed at given index"""
    print(f"\nOpening camera at index {index}...")
    cap = cv2.VideoCapture(index, cv2.CAP_DSHOW)

    if not cap.isOpened():
        print(f"[✗] Could not open camera at index {index}")
        return

    # Optional: set resolution
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)

    print("Feed started! Press 'Q' to quit, 'S' to save a screenshot.\n")

    while True:
        ret, frame = cap.read()

        if not ret:
            print("[✗] Failed to grab frame. Check DroidCam connection.")
            break

        cv2.imshow("DroidCam Feed", frame)

        key = cv2.waitKey(1) & 0xFF
        if key == ord('q') or key == ord('Q'):
            print("Exiting...")
            break
        elif key == ord('s') or key == ord('S'):
            filename = "screenshot.png"
            cv2.imwrite(filename, frame)
            print(f"[✓] Screenshot saved as {filename}")

    cap.release()
    cv2.destroyAllWindows()


# --- MAIN ---
cameras = find_droidcam()

if len(cameras) == 0:
    print("\n[✗] No cameras found. Is DroidCam running on your phone and PC?")

elif len(cameras) == 1:
    print(f"\nOnly one camera found (index {cameras[0]}). Using it.")
    start_droidcam(cameras[0])

else:
    # Use first non-zero index as DroidCam
    droidcam_index = next((i for i in cameras if i != 0), cameras[0])
    print(f"\nUsing DroidCam at index: {droidcam_index}")
    start_droidcam(droidcam_index)