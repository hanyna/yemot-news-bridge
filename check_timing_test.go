package main
import("testing"; "context";"time";"io";"fmt")
func TestTimingLive(t *testing.T){
 start:=time.Date(2026,12,28,19,0,0,0,time.UTC).Unix()
 frags:=c14FragTimes(start,start+93*60)
 var j dvrJoin
 for k:=274;k<=276;k++{
   buf,err:=c14Fragment(context.Background(),frags[k]);if err!=nil {t.Fatal("fetch")}
   pid:=-1; var prev int64; n,bad:=0,0
   for i:=0;i+dvrPacket<=len(buf);i+=dvrPacket{
    p:=buf[i:i+dvrPacket]; if p[1]&64==0{continue}
    id:=int(p[1]&31)<<8|int(p[2])
    pts,ok:=dvrAudioPTS(p)
    if ok {pid=id;if n>0&&pts-prev!=1920&&bad<5 {fmt.Println("DIAG gap",k,n,pts-prev)};prev=pts;n++;continue}
    if id==pid {
       a:=4;if p[3]&32!=0{a+=int(p[4])+1}
       fmt.Println("DIAG position",k,n,a,i,p[3])
       if a<=len(p)&&a+14>len(p){fmt.Printf("DIAG part=%x\n",p[a:]); for w:=i+188;w+188<=len(buf);w+=188{q:=buf[w:w+188];if int(q[1]&31)<<8|int(q[2])==pid{fmt.Printf("DIAG next=%x\n",q[:20]);break}}}
       if bad<5&&a+14<=len(p){fmt.Printf("DIAG invalid k=%d n=%d offset=%d flags=%02x header=%x\n",k,n,a,p[3],p[a:a+14])}
       bad++
    }
   }
   fmt.Println("DIAG fragment",k,n,bad,j.appendTo(io.Discard,buf,int64(k)*4*dvrClock,5580*dvrClock))
 }
}
