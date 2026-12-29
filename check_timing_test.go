package main
import("testing"; "context";"os";"os/exec";"time";"io";"fmt")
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
       if bad<5&&a+14<=len(p){fmt.Printf("DIAG invalid k=%d n=%d offset=%d flags=%02x header=%x\n",k,n,a,p[3],p[a:a+14])}
       bad++
    }
   }
   if err:=j.appendTo(io.Discard,buf,int64(k)*4*dvrClock,5580*dvrClock);err!=nil{t.Fatal(err)};fmt.Println("DIAG fragment OK",k)
 }
}

func TestCheckComplete(t *testing.T){
 start:=time.Date(2026,12,28,19,0,0,0,time.UTC).Unix()
 src:=fmt.Sprintf("c14dvr:%d:%d",start,start+5580)
 f:=t.TempDir()+"/check.ts"
 if err:=downloadC14DVR(src,f);err!=nil{t.Fatal(err)}
 st,_:=os.Stat(f);fmt.Println("DIAG full join",st.Size())
 if _,err:=exec.LookPath("ffmpeg");err==nil{
  if err:=transcode(f,f+".mp3",0,true);err!=nil{t.Fatal(err)}
  seconds:=ffprobeSeconds(f+".mp3")
  if err:=checkDVRLength(src,seconds);err!=nil{t.Fatal(err)}
  fmt.Println("DIAG verified duration",seconds)
 }
}
