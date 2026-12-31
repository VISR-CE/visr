/* Serves the Apple TV import's upload page (host/host_tv_upload.m) on this machine for tools/test_tv_upload.py:
   tv_upload_probe FOLDER [LANGUAGE]. Prints the port, then answers one line for each line read: "code" the code on the TV,
   "status" the status as "STATE MESSAGE", "import NAME" sets the status an import of that file does, "say TEXT"
   ends the import with that message, "fail" as a failed one does. */
#import "../host/host_tv_upload.h"
#include "../../linux/include/halo_player_text.h"
#include <stdio.h>
#include <string.h>

int main(int argc,char **argv) { @autoreleasepool {
    char line[2048];
    if(argc<2 || argc>3)return 2;
    if(argc==3)player_text_use_language(argv[2],NULL,0);
    host_tv_status_set(import_waiting,0,0,@"Starting…");
    host_tv_upload_start([@(argv[1]) stringByAppendingPathComponent:@"upload.iso"],"0",^{});
    /* (the server sets the status last, once it listens: a line answered before that would be overwritten) */
    struct host_tv_status started;NSURL *url=nil;
    while(host_tv_status(&started),started.serial<2 || !(url=[NSURL URLWithString:host_tv_upload_url() ?: @""]).port) {
        if(started.state==import_failed)return 1;
        [NSThread sleepForTimeInterval:0.01];
    }
    printf("%s %d\n",url.host.UTF8String,url.port.intValue);fflush(stdout);
    while(fgets(line,sizeof(line),stdin)) {
        struct host_tv_status status;
        line[strcspn(line,"\n")]=0;
        if(!strncmp(line,"import ",7))host_tv_status_importing(line+7,1,2);
        else if(!strncmp(line,"say ",4))host_tv_status_set(import_failed,0,0,@(line+4));
        else if(!strcmp(line,"fail"))host_tv_status_set(import_failed,0,0,@"Failed.");
        if(!strcmp(line,"code"))printf("%s\n",host_tv_upload_code().UTF8String);
        else {NSString *message=host_tv_status(&status);printf("%d %s\n",status.state,message.UTF8String);}
        fflush(stdout);
    }
    host_tv_upload_stop();
    return 0;
} }
