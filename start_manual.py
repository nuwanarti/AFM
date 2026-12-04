"""Launch the independent simulation-only GUI for manual three-stage positioning."""
import argparse
import os
from pathlib import Path
import sys
import threading
import webbrowser


def main():
    """Start the manual service on a separate port without touching the automated application."""
    parser=argparse.ArgumentParser(description='AFM Manual Control — simulation only')
    parser.add_argument('--port',type=int,default=8766)
    parser.add_argument('--open',action='store_true')
    parser.add_argument('--external-origin',help='Exact HTTPS origin for the private manual-service proxy')
    args=parser.parse_args()
    sys.path.insert(0,str(Path(__file__).resolve().parent/'backend'))
    os.environ.pop('AFM_MANUAL_EXTERNAL_ORIGIN',None)
    if args.external_origin:
        from afm.web_access import external_origin
        try:origin,_=external_origin(args.external_origin)
        except ValueError as error:parser.error(str(error))
        os.environ['AFM_MANUAL_EXTERNAL_ORIGIN']=origin
    import uvicorn
    if args.open:threading.Timer(1,lambda:webbrowser.open(f'http://127.0.0.1:{args.port}/')).start()
    print(f'AFM Manual Control: http://127.0.0.1:{args.port}/\nIndependent simulation only; no physical controllers are opened.')
    uvicorn.run('afm.manual_api:create_app',factory=True,host='127.0.0.1',port=args.port,log_level='warning')


if __name__=='__main__':main()
