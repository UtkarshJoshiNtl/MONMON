/* monitor.c — tiny system monitor (cpu / memory / gpu / cpu temp)
 * build:  gcc -O2 -o monitor monitor.c
 * run:    ./monitor        (ctrl+c to quit)
 * deps:   libc only; nvidia-smi optional for gpu stats
 */
#define _POSIX_C_SOURCE 200809L
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <time.h>
#include <signal.h>
#include <dirent.h>

static volatile int running = 1;
static void stop(int s){ (void)s; running = 0; }

/* ---------- cpu from /proc/stat ---------- */
static double cpu_pct(void){
    static unsigned long long pt=0, pi=0;
    static int have=0;
    FILE *f=fopen("/proc/stat","r");
    if(!f) return -1;
    char line[256];
    if(!fgets(line,sizeof line,f)){ fclose(f); return -1; }
    unsigned long long v[10]={0};
    int n=sscanf(line,"cpu %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu",
        &v[0],&v[1],&v[2],&v[3],&v[4],&v[5],&v[6],&v[7],&v[8],&v[9]);
    fclose(f);
    if(n<4) return -1;
    unsigned long long total=0, idle=v[3]+v[4];
    for(int i=0;i<n&&i<10;i++) total+=v[i];
    double p=-1;
    if(have && total>pt){
        unsigned long long dt=total-pt, di=idle-pi;
        p=100.0*(1.0-(double)di/(double)dt);
        if(p<0)p=0;
        if(p>100)p=100;
    }
    pt=total; pi=idle; have=1;
    return p;
}

/* ---------- memory from /proc/meminfo ---------- */
static void mem_info(unsigned long long *total,unsigned long long *used){
    *total=0;*used=0;
    FILE *f=fopen("/proc/meminfo","r");
    if(!f)return;
    char line[256];
    unsigned long long mt=0,ma=0,mf=0,bu=0,ca=0;
    int got_ma=0;
    while(fgets(line,sizeof line,f)){
        unsigned long long val;
        if(sscanf(line,"MemTotal: %llu kB",&val)==1)mt=val;
        else if(sscanf(line,"MemAvailable: %llu kB",&val)==1){ma=val;got_ma=1;}
        else if(sscanf(line,"MemFree: %llu kB",&val)==1)mf=val;
        else if(sscanf(line,"Buffers: %llu kB",&val)==1)bu=val;
        else if(sscanf(line,"Cached: %llu kB",&val)==1)ca=val;
        if(mt && got_ma)break;
    }
    fclose(f);
    if(!mt)return;
    *total=mt;
    *used = got_ma ? mt-ma : mt-(mf+bu+ca);
    if(*used>*total)*used=*total;
}

/* ---------- cpu temp from /sys/class/thermal ---------- */
static int cpu_temp_c(void){
    DIR *d=opendir("/sys/class/thermal");
    if(!d)return -1;
    struct dirent *e;
    int best=-1, pkg=-1;
    while((e=readdir(d))){
        if(strncmp(e->d_name,"thermal_zone",12))continue;
        char path[512];
        snprintf(path,sizeof path,"/sys/class/thermal/%s/type",e->d_name);
        FILE *tf=fopen(path,"r");
        char type[64]="";
        if(tf){ fgets(type,sizeof type,tf); fclose(tf); }
        snprintf(path,sizeof path,"/sys/class/thermal/%s/temp",e->d_name);
        FILE *vf=fopen(path,"r");
        if(!vf)continue;
        long mv;
        if(fscanf(vf,"%ld",&mv)!=1){fclose(vf);continue;}
        fclose(vf);
        int c=(int)(mv/1000);
        int ispkg = strstr(type,"x86_pkg")||strstr(type,"coretemp")||strstr(type,"cpu");
        if(ispkg){ if(c>pkg)pkg=c; }
        else { if(c>best)best=c; }
    }
    closedir(d);
    if(pkg>0)return pkg;
    return best;
}

/* ---------- gpu via nvidia-smi (optional) ---------- */
static void gpu_info(int *util,int *temp,float *power){
    *util=*temp=-1;*power=-1;
    FILE *p=popen("nvidia-smi --query-gpu=utilization.gpu,temperature.gpu,power.draw --format=csv,noheader,nounits 2>/dev/null","r");
    if(!p)return;
    char line[256];
    if(fgets(line,sizeof line,p)){
        int u,t; float pw;
        if(sscanf(line," %d , %d , %f ",&u,&t,&pw)==3){
            *util=u;*temp=t;*power=pw;
        }
    }
    pclose(p);
}

int main(void){
    signal(SIGINT,stop);
    signal(SIGTERM,stop);
    cpu_pct(); /* prime first sample */
    {
        struct timespec ts={0,50000000L};
        nanosleep(&ts,NULL);
    }

    while(running){
        double c=cpu_pct();
        unsigned long long mt,mu;
        mem_info(&mt,&mu);
        int ct=cpu_temp_c();
        int gu,gt; float gp;
        gpu_info(&gu,&gt,&gp);

        printf("\033[2J\033[H");
        printf("system monitor  (ctrl+c to quit)\n");
        printf("-----------------------------\n");
        {
            char cbuf[32]="", tbuf[32]="";
            if(c>=0) snprintf(cbuf,sizeof cbuf,"%5.1f%%",c); else snprintf(cbuf,sizeof cbuf,"n/a");
            if(ct>=0) snprintf(tbuf,sizeof tbuf,"temp %3dC",ct); else snprintf(tbuf,sizeof tbuf,"temp n/a");
            printf("cpu   : %s %s\n",cbuf,tbuf);
        }
        if(mt)
            printf("mem   : %5llu / %5llu MB  %4.0f%%\n",
                   mu/1024, mt/1024, 100.0*(double)mu/(double)mt);
        else
            printf("mem   : n/a\n");
        if(gu>=0)
            printf("gpu   : util %3d%%  temp %3dC  power %.0fW\n",gu,gt,gp);
        else
            printf("gpu   : n/a (nvidia-smi not found)\n");
        fflush(stdout);

        for(int i=0;i<10 && running;i++){
            struct timespec ts={0,100000000L};
            nanosleep(&ts,NULL);
        }
    }
    printf("\033[2J\033[Hbye\n");
    return 0;
}
