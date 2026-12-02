"""TCP forwarder run inside the helper container (python:3.12-slim): 0.0.0.0:8000 -> <target>:8000.

Needed because Docker does not publish ports of containers that sit only on an --internal
network. The forwarder is attached to a normal bridge (published on 127.0.0.1:8000) AND to
the internal network where the site runs. The site itself never gets outbound access.
The script is passed with `python -c`; argv[1] is the site container name.
"""
SOURCE = r'''
import asyncio, sys
TARGET = (sys.argv[1], 8000)

async def pipe(r, w):
    try:
        while True:
            d = await r.read(65536)
            if not d:
                break
            w.write(d)
            await w.drain()
    except Exception:
        pass
    finally:
        try:
            w.close()
        except Exception:
            pass

async def handle(r, w):
    try:
        tr, tw = await asyncio.open_connection(*TARGET)
    except Exception:
        w.close()
        return
    await asyncio.gather(pipe(r, tw), pipe(tr, w))

async def main():
    s = await asyncio.start_server(handle, "0.0.0.0", 8000)
    await s.serve_forever()

asyncio.run(main())
'''
