import socket,time,sys
T0=time.time()
def ev(*a): print('%7.2f'%(time.time()-T0),*a,flush=True)
s=socket.socket(); s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1); s.bind(('0.0.0.0',5002)); s.listen(2); s.settimeout(1)
conns={}
while time.time()-T0<320:
    try:
        c,a=s.accept(); c.settimeout(0.2)
        c.setsockopt(socket.SOL_SOCKET,socket.SO_KEEPALIVE,1); c.setsockopt(socket.IPPROTO_TCP,socket.TCP_KEEPIDLE,5); c.setsockopt(socket.IPPROTO_TCP,socket.TCP_KEEPINTVL,2); c.setsockopt(socket.IPPROTO_TCP,socket.TCP_KEEPCNT,3)
        conns[c]=time.time(); ev('accepted',a)
    except socket.timeout: pass
    for c in list(conns):
        try:
            d=c.recv(256)
            if d: conns[c]=time.time(); c.sendall(b'ack\n')
            else: ev('peer closed'); c.close(); del conns[c]
        except socket.timeout:
            if time.time()-conns[c]>5 and conns[c]>0: ev('NO DATA from client for >5 s'); conns[c]=-1e9+0
        except OSError as e: ev('conn err',e); c.close(); del conns[c]
ev('server done')
