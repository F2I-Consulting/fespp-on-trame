"""A public sample opened from the Import data dialog (engine/io/samples):
its EPC and its HDF5 fetched from where they are published into the
session's temp dir, then read as files dropped on the dialog are
(upload_endpoint.read_files).

One sample at a time. Each file is written under a ".part" name and given
its own only once whole, so a fetch cut off leaves nothing the reader could
take for the file. A file already on disk is not fetched again: an .h5 may
be open in the reader, and an EPC already read is never read twice.

State: `ui_samples` (the catalogue the dialog lists), `ui_sample_fetch`
({id, file, done, total} while a sample comes, {} otherwise).
"""
import os
import time
from pathlib import Path

from fespp_on_trame.engine.io import samples
from fespp_on_trame.engine.io import upload_endpoint

#: the least time between two progress writes: a 591 MB file comes in thousands of chunks
PROGRESS_EVERY_S = 0.3


async def _fetch(session, url, path, said):
    """`url` streamed into `path` (".part" first); `said(done, total)` along the way."""
    part = path.with_name(path.name + ".part")
    try:
        async with session.get(url) as response:
            response.raise_for_status()
            total = int(response.headers.get("Content-Length") or 0)
            done = 0
            with open(part, "wb") as f:
                async for chunk in response.content.iter_chunked(1 << 20):
                    f.write(chunk)
                    done += len(chunk)
                    said(done, total)
        os.replace(part, path)
    except BaseException:
        try:
            part.unlink()
        except OSError as exc:
            print(f"[Samples] {part.name} not removed: {exc}", flush=True)
        raise


def register(server):
    """The `open_sample` controller and the catalogue the dialog lists."""
    import aiohttp
    from fespp_on_trame.engine.io.temp_dir import temp_dir
    state = server.state
    state.ui_samples = samples.listed()
    state.ui_sample_fetch = {}

    async def open_sample(sample_id):
        sample = samples.find(sample_id)
        if sample is None or state.ui_sample_fetch:
            return
        epc_name = samples.file_name(sample["files"][0])
        loaded = upload_endpoint._loaded_names(server)
        if epc_name in loaded:
            with state:
                state.load_error = f"{sample['title']} is already read in this session."
            return
        folder = Path(temp_dir)
        folder.mkdir(parents=True, exist_ok=True)
        last = [0.0]

        def said(name, done, total):
            now = time.monotonic()
            if now - last[0] >= PROGRESS_EVERY_S or (total and done >= total):
                last[0] = now
                with state:
                    state.ui_sample_fetch = {"id": sample_id, "file": name, "done": done, "total": total}

        with state:
            state.load_error = ""
            state.ui_sample_fetch = {"id": sample_id, "file": epc_name, "done": 0, "total": 0}
        try:
            timeout = aiohttp.ClientTimeout(total=None, sock_connect=30, sock_read=120)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                for url in sample["files"]:
                    name = samples.file_name(url)
                    path = folder / name
                    if path.exists() and (name.lower().endswith(".h5") or name in loaded):
                        print(f"[Samples] {name} already on disk: not fetched again", flush=True)
                        continue
                    print(f"[Samples] fetching {name} from {url}", flush=True)
                    await _fetch(session, url, path, lambda done, total, n=name: said(n, done, total))
        except Exception as exc:
            print(f"[Samples] {sample['title']} not fetched: {exc!r}", flush=True)
            with state:
                state.ui_sample_fetch = {}
                state.load_error = (f"{sample['title']} could not be fetched from where it is published"
                                    f" ({exc}). Try again later, or drop its files here.")
            return
        with state:
            state.ui_sample_fetch = {}
        h5 = [samples.file_name(u) for u in sample["files"][1:]]
        await upload_endpoint.read_files(server, [str(folder / epc_name)], h5, [])

    server.controller.open_sample = open_sample
