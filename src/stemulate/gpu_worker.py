"""Apply the user's GPU allocator budget only inside the isolated Demucs process."""
import sys


def main():
    import torch
    from demucs.separate import main as separate

    device, percent = sys.argv[1:3]
    fraction = int(percent) / 100
    if device == "mps":
        torch.mps.set_per_process_memory_fraction(fraction)
    elif device == "cuda":
        torch.cuda.set_per_process_memory_fraction(fraction)
    else:
        raise ValueError("Unknown GPU device.")
    print(f"{device.upper()} allocator limit: {percent}%", flush=True)
    separate(sys.argv[3:])


if __name__ == "__main__":
    main()
