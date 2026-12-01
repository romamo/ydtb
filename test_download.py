import asyncio
import traceback

from ydtb.config import Config
from ydtb.plugins.oauth import OauthInnerTube
from ydtb.plugins.streams import download, open_video, select_stream

Config.PROXY = None  # e.g. 'http://host:port'
proxies = {"https": Config.PROXY} if Config.PROXY else None

url = 'https://youtu.be/HEWudiLQam4'


async def download_video_async(url):
    try:
        token_file = 'data/tokens/145629422.json'
        device_file = 'data/tokens/1d.json'

        innertube = OauthInnerTube(use_oauth=True, token_file=token_file, device_file=device_file)
        if not innertube.has_bearer_token():
            print("Get oauth first")
            response = innertube.request_bearer_token()
            innertube.fetch_bearer_token()

        youtube = open_video(url, token_file, proxies)
        youtube.register_on_progress_callback(on_progress)
        # stream = youtube.streams.get_lowest_resolution()
        # video = stream.download(output_path=Config.WORKDIR, max_retries=10, timeout=300)

        selection = select_stream(youtube)
        print(f"Selected: {selection.video} + {selection.audio}")

        # Perform an asynchronous download
        print(f"Starting download of: {youtube.title}")
        video = await asyncio.to_thread(download, selection, 'tmp')  # Leverages asyncio's to_thread for blocking calls
        print(f"Download completed: {video}")

    except Exception as e:
        traceback.print_exception(e)
        print(f"An error occurred: {e}")


def on_progress(stream, chunk, bytes_remaining):
    total_size = stream.filesize
    bytes_downloaded = total_size - bytes_remaining
    percentage = (bytes_downloaded / total_size) * 100
    print(f"Progress: {percentage:.2f}%")


# Define your async main function
async def main():
    await download_video_async(url)


# Run the async main function
if __name__ == "__main__":
    asyncio.run(main())
