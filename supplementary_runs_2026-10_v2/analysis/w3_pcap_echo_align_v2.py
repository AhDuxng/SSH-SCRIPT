# W3-I1, SSH, 0 % loss: căn log keystroke của client với pcap phía client (run bổ sung v2).
# A = gói echo về sau khi gói phím rời interface client (đã qua netem của client, gồm 20 ms netem của server).
# B = script nhận ra ký tự sau khi gói echo về. Đồng hồ log (monotonic) được căn với pcap qua percentile 2 của
# (thời điểm gói phím - send_ns) trong từng trial, nên B là cận trên với sai số bằng độ trễ gửi nhỏ nhất.
import subprocess,re,os,numpy as np,pandas as pd
base=os.path.expanduser("~/mnt/supplementary_runs_2026-10_v2/results")
pat=re.compile(r"^(\d+\.\d+) IP \S+\.(\d+) > \S+\.(\d+): Flags \[([^\]]*)\].*length (\d+)")
for p in ["path1_main","path2_second"]:
    d=f"{base}/{p}/E4_timer_recovery_per_socket_low/W3-I1/ssh"
    out=subprocess.run(["tcpdump","-r",d+"/pcap/client_ssh.pcap","-tt","-n","tcp"],capture_output=True,text=True).stdout
    c=[];s=[]
    for l in out.splitlines():
        m=pat.match(l)
        if m and int(m[5])>0:
            (c if int(m[3])==22 else s).append((float(m[1]),int(m[5])))
    kp=np.array([t for t,ln in c if ln==36]); sp=np.array([t for t,ln in s])
    k=pd.read_csv(d+"/results/keystrokes.csv")
    pre=[];post=[];used=0
    for tag,g in k.groupby("trial_tag",sort=False):
        g=g.sort_values("char_index"); sn=g.send_ns.to_numpy()/1e9; rn=g.render_ns.to_numpy()/1e9
        dd=np.diff(sn); best=None
        for j0 in range(0,len(kp)-len(sn)+1):
            e=np.diff(kp[j0:j0+len(sn)])
            sc=np.median(np.abs(e-dd))
            if best is None or sc<best[0]: best=(sc,j0)
        sc,j0=best
        if sc>0.02: continue
        used+=1
        pk=kp[j0:j0+len(sn)]
        off=pk-sn            # = clock offset + pre + 20ms netem
        b0=np.percentile(off,2); rel=off-b0
        R=rn+b0-0.020
        i2=np.searchsorted(sp,R,side='right')-1
        lastp=sp[np.maximum(i2,0)]
        good=(np.abs(rel)<0.005)&(lastp>=pk)
        A=1000*(lastp-pk)[good]; B=1000*(R-lastp)[good]
        pre+=list(zip(A,B,1000*(rn-sn)[good],[g.editor.iloc[0]]*int(good.sum())))
        # echo arrival: first s2c data after pk
        idx=np.searchsorted(sp,pk); ok=idx<len(sp)
        ech=sp[np.minimum(idx,len(sp)-1)]
        po=rn   # L_key - wire - relative pre = post + const
        pass
    df=pd.DataFrame(pre,columns=['A','B','L','ed'])
    print(p,'n',len(df),'L_key mean %.2f | A: echo packet after keystroke packet, median %.2f ms | B: detection after echo packet, median %.2f mean %.2f ms'%(df.L.mean(),df.A.median(),df.B.median(),df.B.mean()))
