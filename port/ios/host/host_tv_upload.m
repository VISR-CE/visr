#import "host_tv_upload.h"
/* The Apple TV import's web page and upload (host_tv_import.m has the import and the setup screen): the player opens the
   page on a phone or computer and sends their own XISO. Uploads need the pairing code shown on the TV and are accepted
   only from private or link-local addresses. Other devices on the network are not trusted: a code can be guessed only
   WRONG_CODES times before it changes, a request has to name the TV's own address, and an upload that stops sending is
   dropped. Foundation and Network only, so port/ios/tests/tv_upload_probe.m runs it
   on a Mac. */
#include <Network/Network.h>
#import "host_text.h"
#include "ios_host.h"
#include "xiso.h"
#include "host_player_text.h"
#include <arpa/inet.h>
#include <fcntl.h>
#include <ifaddrs.h>
#include <net/if.h>
#include <pthread.h>
#include <time.h>
#include <unistd.h>

#if !__has_feature(objc_arc)
#error The upload server requires Objective-C ARC.
#endif

#define HEADER_LIMIT 16384
#define IMAGE_MINIMUM (64ull<<20)
#define IMAGE_MAXIMUM (16ull<<30)
/* The upload is not kept whole: once the image's directories have arrived, only the maps' own
   bytes are written (xiso_plan), and the extraction gives each map's room back as it copies it
   out (xiso_extract_maps_consuming). So an import needs room for the maps once (about 1.9 GB),
   the largest map again, and the start of the image up to its directories (about 0.7 GB on the
   retail disc, freed as soon as they are read): 3 GB free, whatever the image's size. An image
   whose directories come after its maps is stored whole, and needs its own size as well. */
#define IMPORT_FREE (3ull<<30)
/* how much more of the image arrives between looks for its directories */
#define PLAN_INTERVAL (32ull<<20)
/* wrong codes, in all, that one code takes before it is replaced; then no code is looked at for a moment. At six digits
   a guess is right once in a million, and guessing on goes at two a second */
#define WRONG_CODES 10
#ifndef HOST_TV_UPLOAD_WAIT_SECONDS
#define HOST_TV_UPLOAD_WAIT_SECONDS 5
#endif
/* an upload that sends nothing for this long has stopped */
#ifndef HOST_TV_UPLOAD_STALL_SECONDS
#define HOST_TV_UPLOAD_STALL_SECONDS 30
#endif

/* Shared by the server queue, the extraction thread and the setup screen. */
static pthread_mutex_t status_lock=PTHREAD_MUTEX_INITIALIZER;
static struct {
    enum import_state state;
    uint64_t done,total;
    NSString *message;
    unsigned serial;
} status={.message=@""};

static NSString *upload_path;
static void (^received)(void);
static char pairing_code[7];   /* under status_lock: the server changes it, the setup screen shows it */
static unsigned wrong_codes;    /* since the code was made (server queue) */
static double codes_after;      /* no code is looked at before this time (server queue) */
static nw_listener_t listener;
static dispatch_queue_t server_queue;
static uint16_t server_port;

static double uptime(void) { return clock_gettime_nsec_np(CLOCK_UPTIME_RAW)/1e9; }

void host_tv_status_set(enum import_state state,uint64_t done,uint64_t total,NSString *message) {
    pthread_mutex_lock(&status_lock);
    status.state=state;status.done=done;status.total=total;
    if(message)status.message=[message copy];
    status.serial++;
    pthread_mutex_unlock(&status_lock);
}

void host_tv_status_importing(const char *file,uint64_t done,uint64_t total) {
    host_tv_status_set(import_extracting,done,total,host_player_text_filled(_text_tv_upload_importing,PLAYER_TEXT_STRING("file",file)));
}

NSString *host_tv_status(struct host_tv_status *out) {
    pthread_mutex_lock(&status_lock);
    *out=(struct host_tv_status){status.state,status.done,status.total,status.serial};
    NSString *message=status.message;
    pthread_mutex_unlock(&status_lock);
    return message;
}

/* ---------- HTTP */

/* The page with its text to be filled in: @name@ is text of the page, and @script_text@ what its script shows */
static NSString *const page_template=@"<!doctype html><html><head><meta charset=utf-8>"
"<meta name=viewport content='width=device-width,initial-scale=1'><title>@page_title@</title><style>"
":root{color-scheme:light dark;--bg:#f4f5f2;--fg:#15191b;--muted:#5c6468;--card:#fff;--accent:#4f8f3a;--line:#d6dad6}"
"@media (prefers-color-scheme:dark){:root{--bg:#0b1114;--fg:#e8ece9;--muted:#9aa4a8;--card:#141d21;--line:#27343a}}"
"body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.5 -apple-system,system-ui,sans-serif}"
"main{max-width:560px;margin:0 auto;padding:32px 16px}h1{margin:0 0 4px;font-size:28px}p{color:var(--muted);margin:0 0 20px}"
"label{display:block;font-weight:600;margin:16px 0 6px}input[type=text]{font:inherit;font-size:22px;letter-spacing:.2em;width:9ch;padding:6px 10px;"
"border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--fg)}"
"#drop{display:block;border:2px dashed var(--line);border-radius:12px;padding:32px 16px;text-align:center;background:var(--card);cursor:pointer}"
"#drop.over{border-color:var(--accent)}#file{display:none}progress{width:100%;height:12px;margin-top:20px;accent-color:var(--accent)}"
"#status{margin-top:8px;min-height:3em;overflow-wrap:anywhere}</style></head><body><main>"
"<h1>VISR</h1><p>@page_intro@</p>"
"<label for=code>@page_code@</label><input id=code type=text inputmode=numeric autocomplete=off maxlength=6>"
"<label>@page_file@</label><label id=drop for=file>@page_drop@</label>"
"<input id=file type=file accept='.iso,.xiso'><progress id=bar max=1 value=0 hidden></progress><div id=status></div>"
"<script>"
"const text=@script_text@;"
"const $=id=>document.getElementById(id),status=t=>$('status').textContent=t;"
"$('code').value=new URLSearchParams(location.search).get('code')||'';let busy=false;"
"function poll(){fetch('/status').then(r=>r.json()).then(s=>{status(s.message);"
"if(s.total){$('bar').hidden=false;$('bar').value=s.done/s.total}"
"if(s.state=='extracting'||s.state=='receiving')setTimeout(poll,1000);else busy=false}).catch(()=>{status(text.lost);busy=false})}"
"function send(f){if(busy||!f)return;busy=true;const x=new XMLHttpRequest();x.open('PUT','/upload');"
"x.setRequestHeader('X-Halo-Code',$('code').value.trim());$('bar').hidden=false;$('bar').value=0;"
"x.upload.onprogress=e=>{if(e.lengthComputable){$('bar').value=e.loaded/e.total;"
"status(text.sending.replace(/{file}|{percent}/g,m=>m=='{file}'?f.name:Math.floor(100*e.loaded/e.total)))}};"
"x.onload=()=>{if(x.status==200)poll();else{status(x.responseText||text.refused);busy=false}};"
"x.onerror=()=>poll();x.send(f)}"
"$('file').onchange=e=>send(e.target.files[0]);const d=$('drop');"
"d.ondragover=e=>{e.preventDefault();d.classList.add('over')};d.ondragleave=()=>d.classList.remove('over');"
"d.ondrop=e=>{e.preventDefault();d.classList.remove('over');send(e.dataTransfer.files[0])};"
"</script></main></body></html>";

static NSString *upload_page(void)
{
    static const struct { const char *name; enum player_text_entry entry; } texts[]={
        {"@page_title@",_text_tv_upload_page_title},{"@page_intro@",_text_tv_upload_page_intro},
        {"@page_code@",_text_tv_upload_page_code},{"@page_file@",_text_tv_upload_page_file},
        {"@page_drop@",_text_tv_upload_page_drop},
    };
    NSMutableString *html=[page_template mutableCopy];
    for(size_t index=0;index<sizeof(texts)/sizeof(texts[0]);index++)
    {
        NSString *text=[host_player_text(texts[index].entry) stringByReplacingOccurrencesOfString:@"&" withString:@"&amp;"];
        text=[text stringByReplacingOccurrencesOfString:@"<" withString:@"&lt;"];
        [html replaceOccurrencesOfString:@(texts[index].name) withString:text options:NSLiteralSearch range:NSMakeRange(0,html.length)];
    }
    /* JSON is JavaScript, but a "</script>" in it would end the script */
    NSData *json=[NSJSONSerialization dataWithJSONObject:@{@"lost":host_player_text(_text_tv_upload_page_lost),
        /* the page's script puts in the file and the percentage as it sends */
        @"sending":host_player_text_filled(_text_tv_upload_page_sending,PLAYER_TEXT_STRING("file","{file}"),PLAYER_TEXT_STRING("percent","{percent}")),
        @"refused":host_player_text(_text_tv_upload_page_refused)}
        options:NSJSONWritingSortedKeys error:nil];
    NSString *script=[[[NSString alloc] initWithData:json encoding:NSUTF8StringEncoding]
        stringByReplacingOccurrencesOfString:@"<" withString:@"\\u003c"];
    [html replaceOccurrencesOfString:@"@script_text@" withString:script options:NSLiteralSearch range:NSMakeRange(0,html.length)];
    return html;
}

@interface HaloUploadRequest : NSObject
@property(nonatomic,strong) nw_connection_t connection;
@property(nonatomic,strong) NSMutableData *header;
@property(nonatomic) int fd;
@property(nonatomic) uint64_t length,received;
@property(nonatomic) double heard;   /* when the last of the body arrived */
@end
@implementation HaloUploadRequest
@end

static void respond(nw_connection_t connection,int code,NSString *type,NSString *body) {
    NSString *reason=code==200?@"OK":code==400?@"Bad Request":code==403?@"Forbidden":
        code==404?@"Not Found":code==409?@"Conflict":code==413?@"Payload Too Large":code==429?@"Too Many Requests":code==507?@"Insufficient Storage":@"Error";
    NSData *bytes=[body dataUsingEncoding:NSUTF8StringEncoding];
    NSString *head=[NSString stringWithFormat:@"HTTP/1.1 %d %@\r\nContent-Type: %@\r\nContent-Length: %lu\r\n"
        "Cache-Control: no-store\r\nConnection: close\r\n\r\n",code,reason,type,(unsigned long)bytes.length];
    NSMutableData *all=[[head dataUsingEncoding:NSUTF8StringEncoding] mutableCopy];[all appendData:bytes];
    dispatch_data_t data=dispatch_data_create(all.bytes,all.length,server_queue,DISPATCH_DATA_DESTRUCTOR_DEFAULT);
    nw_connection_send(connection,data,NW_CONNECTION_FINAL_MESSAGE_CONTEXT,true,^(nw_error_t error) {
        (void)error;nw_connection_cancel(connection);
    });
}
static void respond_text(nw_connection_t connection,int code,NSString *text) {
    respond(connection,code,@"text/plain; charset=utf-8",text);
}

static NSString *status_json(void) {
    static const char *names[]={"waiting","receiving","extracting","done","failed"};
    pthread_mutex_lock(&status_lock);
    NSDictionary *json=@{@"state":@(names[status.state]),@"done":@(status.done),@"total":@(status.total),
        @"message":status.message};
    pthread_mutex_unlock(&status_lock);
    return [[NSString alloc] initWithData:[NSJSONSerialization dataWithJSONObject:json options:0 error:nil] encoding:NSUTF8StringEncoding];
}

/* Private IPv4 ranges, link-local, loopback and IPv6 unique-local only. */
static BOOL local_peer(nw_connection_t connection) {
    nw_endpoint_t endpoint=nw_connection_copy_endpoint(connection);
    if(nw_endpoint_get_type(endpoint)!=nw_endpoint_type_address)return NO;
    const struct sockaddr *address=nw_endpoint_get_address(endpoint);
    if(address->sa_family==AF_INET) {
        uint32_t ip=ntohl(((const struct sockaddr_in *)address)->sin_addr.s_addr);
        return (ip>>24)==10 || (ip>>24)==127 || (ip>>20)==0xAC1 || (ip>>16)==0xC0A8 || (ip>>16)==0xA9FE;
    }
    if(address->sa_family==AF_INET6) {
        const struct in6_addr *ip=&((const struct sockaddr_in6 *)address)->sin6_addr;
        if(IN6_IS_ADDR_V4MAPPED(ip)) {
            uint32_t v4=((uint32_t)ip->s6_addr[12]<<24)|((uint32_t)ip->s6_addr[13]<<16)|((uint32_t)ip->s6_addr[14]<<8)|ip->s6_addr[15];
            return (v4>>24)==10 || (v4>>24)==127 || (v4>>20)==0xAC1 || (v4>>16)==0xC0A8 || (v4>>16)==0xA9FE;
        }
        return IN6_IS_ADDR_LOOPBACK(ip) || IN6_IS_ADDR_LINKLOCAL(ip) || (ip->s6_addr[0]&0xFE)==0xFC;
    }
    return NO;
}

/* the parts of the image being received that the import will read (xiso_plan); none until its
   directories have arrived */
static struct xiso_range plan[XISO_PLAN_RANGES];
static int plan_count;
static uint64_t plan_tried;

static BOOL write_at(int fd,const unsigned char *bytes,size_t size,uint64_t offset) {
    while(size) {
        ssize_t count=pwrite(fd,bytes,size,(off_t)offset);
        if(count<0 && errno==EINTR)continue;
        if(count<=0)return NO;
        bytes+=count;offset+=(uint64_t)count;size-=(size_t)count;
    }
    return YES;
}

/* Writes the next bytes of the image at their own place in the file: all of them until the plan
   is known, then only what the plan keeps (the file has the image's full length, with holes). */
static BOOL image_write(int fd,const unsigned char *bytes,size_t size,uint64_t offset) {
    if(!plan_count)return write_at(fd,bytes,size,offset);
    for(int i=0;i<plan_count;i++) {
        uint64_t start=plan[i].start>offset?plan[i].start:offset;
        uint64_t end=plan[i].end<offset+size?plan[i].end:offset+size;
        if(start<end && !write_at(fd,bytes+(start-offset),(size_t)(end-start),start))return NO;
    }
    return YES;
}

/* Looks for the image's directories in what has arrived; with them, frees what was written and is
   not needed. */
static void image_plan(int fd,uint64_t received,uint64_t total) {
    if(plan_count || received<plan_tried+PLAN_INTERVAL)return;
    plan_tried=received;
    plan_count=xiso_plan(upload_path.fileSystemRepresentation,received,total,plan,XISO_PLAN_RANGES);
    if(!plan_count)return;
    uint64_t kept=0,from=0;
    for(int i=0;i<plan_count;i++) {
        if(plan[i].start<received)xiso_free_range(fd,from,plan[i].start<received?plan[i].start:received);
        from=plan[i].end;kept+=plan[i].end-plan[i].start;
    }
    if(from<received)xiso_free_range(fd,from,received);
    host_logf(HOST_LOG_INFO,"upload: the image's directories arrived in its first %llu MB; keeping %llu MB of %llu (%d parts)",
        (unsigned long long)(received>>20),(unsigned long long)(kept>>20),(unsigned long long)(total>>20),plan_count);
}

static void upload_failed(HaloUploadRequest *request,NSString *message) {
    if(request.fd>=0){close(request.fd);request.fd=-1;}
    [NSFileManager.defaultManager removeItemAtPath:upload_path error:nil];
    host_logf(HOST_LOG_ERROR,"upload failed: %s",message.UTF8String);
    host_tv_status_set(import_failed,0,0,message);
}

/* Returns NO once the request has failed. */
static BOOL upload_append(HaloUploadRequest *request,const void *bytes,size_t size) {
    uint64_t remaining=request.length-request.received;
    if(size>remaining)size=(size_t)remaining;
    if(!image_write(request.fd,bytes,size,request.received)) {
        upload_failed(request,host_player_text(_text_tv_upload_storage_receiving));
        respond_text(request.connection,507,host_player_text(_text_tv_upload_storage));
        return NO;
    }
    request.received+=size;request.heard=uptime();
    image_plan(request.fd,request.received,request.length);
    host_tv_status_set(import_receiving,request.received,request.length,host_player_text(_text_tv_upload_receiving));
    return YES;
}

static void upload_finish(HaloUploadRequest *request) {
    close(request.fd);request.fd=-1;
    host_logf(HOST_LOG_INFO,"upload received: %llu bytes",(unsigned long long)request.received);
    host_tv_status_set(import_extracting,0,0,host_player_text(_text_tv_upload_checking));
    respond_text(request.connection,200,host_player_text(_text_tv_upload_received));
    received();
}

/* Drops the upload once nothing has arrived for the stall time, so the player can send it again: a phone that left the
   network does not close its connection. An upload that ended has no file open. */
static void watch_upload(HaloUploadRequest *request) {
    if(request.fd<0)return;
    double left=request.heard+HOST_TV_UPLOAD_STALL_SECONDS-uptime();
    if(left<=0) {
        upload_failed(request,host_player_text(_text_tv_upload_stopped));
        nw_connection_cancel(request.connection);return;
    }
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW,(int64_t)(left*NSEC_PER_SEC)+NSEC_PER_MSEC),server_queue,^{watch_upload(request);});
}

static void receive_body(HaloUploadRequest *request) {
    nw_connection_receive(request.connection,1,1u<<20,^(dispatch_data_t content,nw_content_context_t context,bool complete,nw_error_t error) {
        (void)context;
        if(request.fd<0)return;   /* watch_upload dropped it */
        __block BOOL ok=YES;
        if(content) dispatch_data_apply(content,^bool(dispatch_data_t region,size_t offset,const void *buffer,size_t size) {
            (void)region;(void)offset;ok=upload_append(request,buffer,size);return ok;
        });
        if(!ok)return;
        if(request.received==request.length){upload_finish(request);return;}
        if(error || complete) {
            upload_failed(request,host_player_text(_text_tv_upload_stopped));
            nw_connection_cancel(request.connection);return;
        }
        receive_body(request);
    });
}

static NSString *header_value(NSArray<NSString *> *lines,NSString *name) {
    for(NSString *line in lines) {
        NSRange colon=[line rangeOfString:@":"];
        if(colon.location!=NSNotFound && [[line substringToIndex:colon.location] caseInsensitiveCompare:name]==NSOrderedSame)
            return [[line substringFromIndex:colon.location+1] stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceCharacterSet];
    }
    return nil;
}

/* A code other than the one before. */
static void new_code(void) {
    char next[sizeof(pairing_code)];
    do snprintf(next,sizeof(next),"%06u",arc4random_uniform(1000000));while(!strcmp(next,pairing_code));
    pthread_mutex_lock(&status_lock);memcpy(pairing_code,next,sizeof(next));pthread_mutex_unlock(&status_lock);
    wrong_codes=0;
}

/* Whether the request may upload; answers it if not. Every wrong code counts, whoever sent it: a device can take any
   number of addresses. The comparison takes the same time however much of the code is right. */
static BOOL code_accepted(nw_connection_t connection,NSString *code) {
    char given[sizeof(pairing_code)]={0};
    const char *text=code.UTF8String;
    if(!text || !*text) {respond_text(connection,403,host_player_text(_text_tv_upload_wrong_code));return NO;}
    if(uptime()<codes_after) {respond_text(connection,429,host_player_text(_text_tv_upload_too_many));return NO;}
    BOOL whole=strlcpy(given,text,sizeof(given))==sizeof(given)-1;
    if(!timingsafe_bcmp(given,pairing_code,sizeof(given)) && whole)return YES;
    if(++wrong_codes<WRONG_CODES) {respond_text(connection,403,host_player_text(_text_tv_upload_wrong_code));return NO;}
    new_code();codes_after=uptime()+HOST_TV_UPLOAD_WAIT_SECONDS;
    host_logf(HOST_LOG_WARN,"upload: %d wrong codes; the TV shows a new one",WRONG_CODES);
    respond_text(connection,403,host_player_text(_text_tv_upload_new_code));
    return NO;
}

static void start_upload(HaloUploadRequest *request,NSArray<NSString *> *lines,NSData *rest) {
    nw_connection_t connection=request.connection;
    NSString *code=header_value(lines,@"X-Halo-Code");
    NSString *length=header_value(lines,@"Content-Length");
    NSString *expect=header_value(lines,@"Expect");
    unsigned long long size=length.longLongValue>0?(unsigned long long)length.longLongValue:0;
    pthread_mutex_lock(&status_lock);enum import_state state=status.state;pthread_mutex_unlock(&status_lock);
    uint64_t available=xiso_free_space(upload_path.stringByDeletingLastPathComponent.fileSystemRepresentation);
    /* (before the code, so that nobody guesses, or changes the code on the TV, while the player's image arrives) */
    if(state!=import_waiting && state!=import_failed) {respond_text(connection,409,host_player_text(_text_tv_upload_busy));return;}
    if(!code_accepted(connection,code))return;
    if(size<IMAGE_MINIMUM || size>IMAGE_MAXIMUM) {respond_text(connection,413,host_player_text(_text_tv_upload_wrong_size));return;}
    if(available<IMPORT_FREE) {
        host_logf(HOST_LOG_ERROR,"upload refused: %llu MB free, %llu needed",available>>20,IMPORT_FREE>>20);
        char needed[32],free_now[32];
        snprintf(needed,sizeof(needed),"%.1f",IMPORT_FREE/1e9);snprintf(free_now,sizeof(free_now),"%.1f",available/1e9);
        respond_text(connection,507,host_player_text_filled(_text_tv_upload_needs_space,
            PLAYER_TEXT_STRING("needed",needed),PLAYER_TEXT_STRING("available",free_now)));return;
    }
    request.fd=open(upload_path.fileSystemRepresentation,O_RDWR|O_CREAT|O_TRUNC,0600);
    /* (the image's full length from the start: what the plan leaves out stays a hole) */
    if(request.fd<0 || ftruncate(request.fd,(off_t)size)) {
        if(request.fd>=0){close(request.fd);request.fd=-1;}
        respond_text(connection,507,host_player_text(_text_tv_upload_cannot_store));return;
    }
    plan_count=0;plan_tried=0;
    host_logf(HOST_LOG_INFO,"upload: %llu MB free on the Apple TV",available>>20);
    request.length=size;request.received=0;request.heard=uptime();
    host_logf(HOST_LOG_INFO,"upload started: %llu bytes",size);
    host_tv_status_set(import_receiving,0,size,host_player_text(_text_tv_upload_receiving));
    if(expect && [expect caseInsensitiveCompare:@"100-continue"]==NSOrderedSame) {
        dispatch_data_t data=dispatch_data_create("HTTP/1.1 100 Continue\r\n\r\n",25,server_queue,DISPATCH_DATA_DESTRUCTOR_DEFAULT);
        nw_connection_send(connection,data,NW_CONNECTION_DEFAULT_MESSAGE_CONTEXT,true,^(nw_error_t error){(void)error;});
    }
    if(rest.length && !upload_append(request,rest.bytes,rest.length))return;
    if(request.received==request.length){upload_finish(request);return;}
    watch_upload(request);
    receive_body(request);
}

/* Whether the bytes (4 or 16) are an address of one of this device's interfaces. */
static BOOL own_address(int family,const void *bytes) {
    struct ifaddrs *list=NULL;BOOL found=NO;
    if(getifaddrs(&list))return NO;
    for(struct ifaddrs *entry=list;entry && !found;entry=entry->ifa_next) {
        const struct sockaddr *address=entry->ifa_addr;
        if(!address || address->sa_family!=family)continue;
        if(family==AF_INET)found=!memcmp(&((const struct sockaddr_in *)address)->sin_addr,bytes,sizeof(struct in_addr));
        else {
            /* (the system keeps a link-local address's interface in its second word) */
            struct in6_addr own=((const struct sockaddr_in6 *)address)->sin6_addr;
            if(IN6_IS_ADDR_LINKLOCAL(&own))own.s6_addr[2]=own.s6_addr[3]=0;
            found=!memcmp(&own,bytes,sizeof(own));
        }
    }
    freeifaddrs(list);
    return found;
}

/* Whether a Host header names this server: one of the device's addresses, or its name, with the server's port or none. A
   page from elsewhere can point its own name at this address (DNS rebinding), and the browser then lets it send
   requests here, but they carry that name. */
static BOOL own_host(NSString *host) {
    NSString *name=host,*port=nil;
    NSRange end=[host hasPrefix:@"["]?[host rangeOfString:@"]"]:[host rangeOfString:@":"];
    BOOL bracketed=[host hasPrefix:@"["];
    if(bracketed) {
        if(end.location==NSNotFound)return NO;
        name=[host substringWithRange:NSMakeRange(1,end.location-1)];
        NSString *rest=[host substringFromIndex:end.location+1];
        if(rest.length && ![rest hasPrefix:@":"])return NO;
        if(rest.length)port=[rest substringFromIndex:1];
        name=[name componentsSeparatedByString:@"%"].firstObject;   /* (the interface of a link-local address) */
    } else if(end.location!=NSNotFound) {
        name=[host substringToIndex:end.location];port=[host substringFromIndex:end.location+1];
    }
    if(!name.length || (port && ![port isEqualToString:[NSString stringWithFormat:@"%u",server_port]]))return NO;
    struct in6_addr address;
    if(bracketed)return inet_pton(AF_INET6,name.UTF8String,&address)==1 && own_address(AF_INET6,&address);
    if(inet_pton(AF_INET,name.UTF8String,&address)==1)return own_address(AF_INET,&address);
    char own[256]={0};
    if(gethostname(own,sizeof(own)-1) || !own[0])return NO;
    NSString *mine=host_text(own),*local=[[mine componentsSeparatedByString:@"."].firstObject stringByAppendingString:@".local"];
    return [name caseInsensitiveCompare:mine]==NSOrderedSame || [name caseInsensitiveCompare:local]==NSOrderedSame;
}

static void handle_request(HaloUploadRequest *request,NSString *head,NSData *rest) {
    nw_connection_t connection=request.connection;
    NSArray<NSString *> *lines=[head componentsSeparatedByString:@"\r\n"];
    NSArray<NSString *> *words=[lines.firstObject componentsSeparatedByString:@" "];
    NSString *method=words.count>1?words[0]:@"",*path=words.count>1?words[1]:@"";
    path=[path componentsSeparatedByString:@"?"].firstObject;
    if(!own_host(header_value(lines,@"Host")))
        respond_text(connection,403,host_player_text(_text_tv_upload_open_address));
    else if([method isEqualToString:@"GET"] && [path isEqualToString:@"/"])
        respond(connection,200,@"text/html; charset=utf-8",upload_page());
    else if([method isEqualToString:@"GET"] && [path isEqualToString:@"/status"])
        respond(connection,200,@"application/json",status_json());
    else if([method isEqualToString:@"PUT"] && [path isEqualToString:@"/upload"])
        start_upload(request,lines,rest);
    else
        respond_text(connection,404,host_player_text(_text_tv_upload_not_found));
}

static void receive_header(HaloUploadRequest *request) {
    nw_connection_receive(request.connection,1,HEADER_LIMIT,^(dispatch_data_t content,nw_content_context_t context,bool complete,nw_error_t error) {
        (void)context;
        if(content) dispatch_data_apply(content,^bool(dispatch_data_t region,size_t offset,const void *buffer,size_t size) {
            (void)region;(void)offset;[request.header appendBytes:buffer length:size];return true;
        });
        NSRange end=[request.header rangeOfData:[NSData dataWithBytes:"\r\n\r\n" length:4] options:0 range:NSMakeRange(0,request.header.length)];
        if(end.location!=NSNotFound) {
            NSString *head=[[NSString alloc] initWithData:[request.header subdataWithRange:NSMakeRange(0,end.location)] encoding:NSUTF8StringEncoding];
            NSData *rest=[request.header subdataWithRange:NSMakeRange(end.location+4,request.header.length-end.location-4)];
            request.header=nil;
            if(!head){respond_text(request.connection,400,host_player_text(_text_tv_upload_bad_request));return;}
            handle_request(request,head,rest);
            return;
        }
        if(request.header.length>=HEADER_LIMIT || error || complete) {
            nw_connection_cancel(request.connection);request.header=nil;return;
        }
        receive_header(request);
    });
}

static void accept_connection(nw_connection_t connection) {
    nw_connection_set_queue(connection,server_queue);
    nw_connection_start(connection);
    if(!local_peer(connection)) {nw_connection_cancel(connection);return;}
    HaloUploadRequest *request=[HaloUploadRequest new];
    request.connection=connection;request.header=[NSMutableData new];request.fd=-1;
    receive_header(request);
}

static void start_listener(const char *port) {
    nw_parameters_t parameters=nw_parameters_create_secure_tcp(NW_PARAMETERS_DISABLE_PROTOCOL,NW_PARAMETERS_DEFAULT_CONFIGURATION);
    nw_parameters_set_reuse_local_address(parameters,true);
    nw_listener_t created=nw_listener_create_with_port(port,parameters);
    if(!created) {host_tv_status_set(import_failed,0,0,host_player_text(_text_tv_upload_server_failed));return;}
    listener=created;
    nw_listener_set_queue(created,server_queue);
    nw_listener_set_new_connection_handler(created,^(nw_connection_t connection){accept_connection(connection);});
    nw_listener_set_state_changed_handler(created,^(nw_listener_state_t state,nw_error_t error) {
        (void)error;
        if(state==nw_listener_state_ready) {
            server_port=nw_listener_get_port(created);
            host_logf(HOST_LOG_INFO,"import server listening on port %u",server_port);
            host_tv_status_set(import_waiting,0,0,host_player_text(_text_tv_upload_waiting));
        } else if(state==nw_listener_state_failed && created==listener) {
            nw_listener_cancel(created);
            /* The usual port is taken: let the system pick one. */
            if(strcmp(port,"0"))start_listener("0");
            else host_tv_status_set(import_failed,0,0,host_player_text(_text_tv_upload_server_failed));
        }
    });
    nw_listener_start(created);
}

void host_tv_upload_start(NSString *path,const char *port,void (^whenReceived)(void)) {
    upload_path=[path copy];received=[whenReceived copy];
    new_code();
    server_queue=dispatch_queue_create("halo.import",DISPATCH_QUEUE_SERIAL);
    start_listener(port);
}
void host_tv_upload_stop(void) { dispatch_sync(server_queue,^{nw_listener_cancel(listener);listener=nil;}); }
NSString *host_tv_upload_code(void) {
    char code[sizeof(pairing_code)];
    pthread_mutex_lock(&status_lock);memcpy(code,pairing_code,sizeof(code));pthread_mutex_unlock(&status_lock);
    return @(code);
}

static NSString *local_address(void) {
    struct ifaddrs *list=NULL,*entry;NSString *found=nil,*fallback=nil;
    if(getifaddrs(&list))return nil;
    for(entry=list;entry;entry=entry->ifa_next) {
        if(!entry->ifa_addr || entry->ifa_addr->sa_family!=AF_INET)continue;
        if(!(entry->ifa_flags&IFF_UP) || (entry->ifa_flags&IFF_LOOPBACK))continue;
        char text[INET_ADDRSTRLEN];
        inet_ntop(AF_INET,&((struct sockaddr_in *)entry->ifa_addr)->sin_addr,text,sizeof(text));
        if(!strncmp(entry->ifa_name,"en",2)){if(!found)found=@(text);}
        else if(!fallback)fallback=@(text);
    }
    freeifaddrs(list);
    return found?:fallback;
}

NSString *host_tv_upload_url(void) {
    NSString *address=local_address();
    return address && server_port?[NSString stringWithFormat:@"http://%@:%u",address,server_port]:nil;
}
