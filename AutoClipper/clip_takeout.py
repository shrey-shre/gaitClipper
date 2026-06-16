import argparse
import csv
import re
import subprocess
from datetime import datetime, timedelta
from pathlib import Path


VIDEO_TIME_PATTERN = re.compile(r"(\d{4})_(\d{2})_(\d{2})_(\d{2})_(\d{2})_(\d{2})")

FFMPEG_PATH = Path.home() / "Downloads" / "ffmpeg"
FFPROBE_PATH = Path.home() / "Downloads" / "ffprobe"

def parse_video_start_time(video_path):
    match = VIDEO_TIME_PATTERN.search(video_path.name)
    if not match:
        return None

    year, month, day, hour, minute, second = map(int, match.groups())
    return datetime(year, month, day, hour, minute, second)


def parse_csv_time(value):
    return datetime.strptime(value.strip(), "%m/%d/%Y, %I:%M:%S %p")


def get_video_duration_seconds(video_path):
    command = [
        str(FFPROBE_PATH),
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=nokey=1:noprint_wrappers=1",
        str(video_path)
    ]

    result = subprocess.run(command, capture_output=True, text=True)

    if result.returncode != 0:
        raise RuntimeError(f"ffprobe failed for {video_path}")

    return float(result.stdout.strip())


def build_video_index(video_folder):
    videos = []

    for video_path in sorted(video_folder.rglob("*.mp4")):
        start_time = parse_video_start_time(video_path)

        if start_time is None:
            print(f"Skipping video with unknown timestamp: {video_path.name}")
            continue

        duration = get_video_duration_seconds(video_path)
        end_time = start_time + timedelta(seconds=duration)

        videos.append({
            "path": video_path,
            "start": start_time,
            "end": end_time,
            "duration": duration
        })

    return videos


def find_video_for_clip(videos, clip_start, clip_end):
    for video in videos:
        if video["start"] <= clip_start and video["end"] >= clip_end:
            return video

    return None


def safe_filename(text):
    text = str(text)
    text = re.sub(r"[^a-zA-Z0-9_-]+", "_", text)
    return text.strip("_")


def clip_video(input_video, output_video, start_offset_seconds, duration_seconds):
    command = [
        FFMPEG_PATH,
        "-y",
        "-ss", str(start_offset_seconds),
        "-i", str(input_video),
        "-t", str(duration_seconds),
        "-c:v", "libx264",
        "-c:a", "aac",
        "-preset", "veryfast",
        str(output_video)
    ]

    subprocess.run(command, check=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--videos", required=True, help="Folder containing Google Takeout .mp4 videos")
    parser.add_argument("--csv", required=True, help="Tracker CSV export")
    parser.add_argument("--output", default="output_clips", help="Output folder")
    parser.add_argument("--offset-seconds", type=float, default=0, help="Camera time offset in seconds")
    parser.add_argument("--participant", default=None, help="Optional participant filter, example: p1")
    parser.add_argument("--set", default=None, help="Optional set filter, example: Indoor Day")
    args = parser.parse_args()

    video_folder = Path(args.videos)
    csv_path = Path(args.csv)
    output_folder = Path(args.output)
    output_folder.mkdir(parents=True, exist_ok=True)

    print("Indexing videos...")
    videos = build_video_index(video_folder)
    print(f"Found {len(videos)} videos.")

    clip_count = 1
    missed = []

    with open(csv_path, newline="", encoding="utf-8") as file:
        reader = csv.DictReader(file)

        for row in reader:
            if row["Status"] != "completed":
                continue

            if args.participant and row["Participant"] != args.participant:
                continue

            if args.set and row["Set"] != args.set:
                continue

            clip_start = parse_csv_time(row["Clip Start"]) + timedelta(seconds=args.offset_seconds)
            clip_end = parse_csv_time(row["Clip End"]) + timedelta(seconds=args.offset_seconds)

            video = find_video_for_clip(videos, clip_start, clip_end)

            if not video:
                missed.append(row)
                print(f"MISS: {row['Participant']} {row['Set']} {row['Event']} {clip_start} → {clip_end}")
                continue

            start_offset = (clip_start - video["start"]).total_seconds()
            duration = (clip_end - clip_start).total_seconds()

            participant = safe_filename(row["Participant"])
            set_name = safe_filename(row["Set"])
            event_name = safe_filename(row["Event"])

            output_name = f"{clip_count:03d}_{participant}_{set_name}_{event_name}.mp4"
            output_path = output_folder / output_name

            print(f"Clipping {output_name}")
            clip_video(video["path"], output_path, start_offset, duration)

            clip_count += 1

    print()
    print(f"Done. Created {clip_count - 1} clips.")
    print(f"Missed {len(missed)} clips.")

    if missed:
        missed_path = output_folder / "missed_clips.csv"

        with open(missed_path, "w", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(file, fieldnames=missed[0].keys())
            writer.writeheader()
            writer.writerows(missed)

        print(f"Missed clips saved to: {missed_path}")


if __name__ == "__main__":
    main()