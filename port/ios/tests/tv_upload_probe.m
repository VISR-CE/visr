/* Serves the Apple TV import's upload page (host/host_tv_upload.m) on this machine for tools/test_tv_upload.py:
   tv_upload_probe FOLDER. Prints the port, then answers one line for each line read: "code" the code on the TV,
   "status" the status as "STATE MESSAGE", "import NAME" sets the status an import of that file does, "say TEXT"
   ends the import with that message, "fail" as a failed one does. */
#import "../host/host_tv_upload.h"
#include <stdarg.h>
#include <stdio.h>
#include <string.h>

/* fake: the log goes to stderr, since stdout answers the test */
void host_logf(int priority,const char *format,...) {
    va_list arguments;(void)priority;
    va_start(arguments,format);vfprintf(stderr,format,arguments);va_end(arguments);fputc('\n',stderr);
}
int main(int argc,char **argv) { @autoreleasepool {
    char line[2048];
    if(argc!=2)return 2;
    host_tv_status_set(import_waiting,0,0,@"Starting…");
    host_tv_upload_start([@(argv[1]) stringByAppendingPathComponent:@"upload.iso"],"0",^{});
    NSURL *url=nil;
    while(!(url=[NSURL URLWithString:host_tv_upload_url() ?: @""]).port) {
        struct host_tv_status status;host_tv_status(&status);
        if(status.state==import_failed)return 1;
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
