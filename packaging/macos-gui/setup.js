/* Standalone macOS setup UI, using the system JavaScript for Automation bridge.
   No Python, Homebrew, Xcode, external UI dependency or network access needed
   to display the setup window. The engine owns all installation changes. */

function stageFromLog(log, mode, previous) {
    var step = previous || 0;
    var match, pattern = /\[(\d)\/6\]/g;
    if (mode === "full" || mode === "force") {
        while ((match = pattern.exec(log)) !== null) {
            step = Math.max(step, Math.min(6, Number(match[1])));
        }
        var labels = ["Checking installer resources", "Checking Homebrew", "Installing system dependencies",
            "Preparing isolated Python", "Installing Python packages", "Downloading and verifying AI models",
            "Creating the application launcher"];
        return {step:step, total:6, label:labels[step]};
    }
    if (log.indexOf("Installing Stemulate") !== -1) step = Math.max(step,2);
    if (log.indexOf("Verified Stemulate") !== -1) step = Math.max(step,3);
    step = Math.max(step,1);
    return {step:step,total:3,label:["","Checking previous installation","Updating the application package","Verifying and creating launcher"][step]};
}

function modeForIndex(eligible, index) {
    return (eligible ? ["update","full","force"] : ["full","force"])[index] || "full";
}

function run(argv) {
    ObjC.import("Cocoa");
    var resources = String(argv[0]), session = String(argv[1]),
        prior = String(argv[2] || ""), home = String(argv[3]);
    var app = $.NSApplication.sharedApplication;
    app.setActivationPolicy($.NSApplicationActivationPolicyRegular);
    var manager = $.NSFileManager.defaultManager;
    var eligible = prior === "0.1.10";
    var phase = "idle", mode = eligible ? "update" : "full", step = 0;
    var task = null, timer = null, lastLog = "";
    var controller, window, status, detail, progress, spinner, select, install, closeButton, logs, logView;

    function text(x,y,w,h,value,size,bold,color) {
        var field = $.NSTextField.alloc.initWithFrame($.NSMakeRect(x,y,w,h));
        field.bezeled = false;
        field.drawsBackground = false;
        field.editable = false;
        field.selectable = true;
        field.stringValue = $(value);
        field.font = bold ? $.NSFont.boldSystemFontOfSize(size) : $.NSFont.systemFontOfSize(size);
        field.textColor = color || $.NSColor.labelColor;
        field.lineBreakMode = $.NSLineBreakByWordWrapping;
        window.contentView.addSubview(field);
        return field;
    }
    function button(x,y,w,label,action) {
        var item = $.NSButton.alloc.initWithFrame($.NSMakeRect(x,y,w,32));
        item.title = $(label);
        item.bezelStyle = $.NSRoundedBezelStyle;
        item.target = controller;
        item.action = action;
        window.contentView.addSubview(item);
        return item;
    }
    function exists(p) { return !!manager.fileExistsAtPath($(p)); }
    function remove(p) { if(exists(p)) manager.removeItemAtPathError($(p),null); }
    function read(p) {
        if (!exists(p)) return "";
        try { return String(ObjC.unwrap($.NSString.stringWithContentsOfFileEncodingError($(p),$.NSUTF8StringEncoding,null)) || ""); }
        catch (_) { return ""; }
    }
    function tail(p) {
        if (!exists(p)) return "";
        var fd = null;
        try {
            fd = $.NSFileHandle.fileHandleForReadingAtPath($(p));
            var end = Number(fd.seekToEndOfFile);
            fd.seekToFileOffset(Math.max(0,end-60000));
            var data = fd.readDataToEndOfFile;
            var raw;
            try { raw=ObjC.unwrap($.NSString.alloc.initWithDataEncoding(data,$.NSUTF8StringEncoding)); } catch (_) {}
            if (typeof raw !== "string") raw=ObjC.unwrap($.NSString.alloc.initWithDataEncoding(data,$.NSISOLatin1StringEncoding));
            return String(raw || "").replace(/\r\n/g,"\n").replace(/\r/g,"\n");
        } catch (_) { return ""; }
        finally { if (fd) { try { fd.closeFile; } catch (_) {} } }
    }
    function setLog(value) {
        if (value === lastLog) return;
        lastLog = value;
        logView.string = $(value);
        logView.scrollRangeToVisible($.NSMakeRange(value.length,0));
    }
    function statusText(title,subtitle) {
        status.stringValue = $(title); detail.stringValue = $(subtitle);
    }
    function openPath(path) { return !!$.NSWorkspace.sharedWorkspace.openFile($(path)); }
    function alert(title,message) {
        var a=$.NSAlert.alloc.init; a.messageText=$(title); a.informativeText=$(message); a.addButtonWithTitle("OK"); a.runModal;
    }
    function launchTask(executable,args) {
        var t=$.NSTask.alloc.init;
        t.launchPath=$(executable);
        t.arguments=$(args);
        var nullDevice=$.NSFileHandle.fileHandleWithNullDevice;
        t.standardInput=nullDevice; t.standardOutput=nullDevice; t.standardError=nullDevice;
        t.launch;
        return t;
    }
    function command(executable,args) {
        var t=launchTask(executable,args); t.waitUntilExit; return Number(t.terminationStatus);
    }
    function chooseMode() {
        mode=modeForIndex(eligible,Number(select.indexOfSelectedItem));
        step=0; progress.maxValue=mode==="update"?3:6; progress.doubleValue=0;
        if (phase==="idle" || phase==="failed") {
            statusText(mode==="force"?"Ready for force repair":"Ready to "+(mode==="update"?"update":"install"),
                mode==="update"?"Reuses your installed Python, dependencies and model weights. No downloads.":
                mode==="force"?"Stops stuck jobs and installs fresh Python, packages, models and cache. Completed projects preserved.":
                "Installs or repairs the app and missing dependencies; allows several GB of downloads.");
            install.title=$(mode==="force"?"Force repair":mode==="update"?"Update Stemulate":"Install Stemulate");
        }
    }
    function runningState() {
        select.enabled=false; install.enabled=false; closeButton.enabled=false;
        spinner.startAnimation(null);
    }
    function finish(ok, explanation) {
        phase=ok?"done":"failed";
        spinner.stopAnimation(null);
        closeButton.enabled=true; install.enabled=true; select.enabled=!ok;
        if(ok){
            progress.doubleValue=progress.maxValue;
            statusText("Stemulate is ready","Installed for this account in ~/Applications. Existing project files are unchanged.");
            install.title=$("Open Stemulate");
        }else{
            statusText("Setup did not complete",(explanation || "Review the log, address the error, then retry.")+(mode!=="force"?" Try Force clean install for damaged local state.":""));
            install.title=$("Retry setup");
        }
    }
    function startEngine() {
        phase="installing"; runningState();
        remove(session+"/result"); remove(session+"/result.tmp");
        setLog(""); step=0; progress.doubleValue=0;
        statusText("Starting setup","Keep this window open while packages and model weights are checked.");
        try {
            task=launchTask("/bin/bash",[resources+"/run-setup.sh",resources,session,mode]);
        } catch (err) { finish(false,"Could not start the installation engine. "+String(err)); }
    }
    function startBootstrap() {
        var a=$.NSAlert.alloc.init;
        a.messageText=$("Homebrew needs one interactive step");
        a.informativeText=$("Stemulate will open Terminal to install official Homebrew. Enter your Mac password only at its sudo prompt. Apple may also ask to install Command Line Tools. The graphical setup will continue when Homebrew finishes.");
        a.addButtonWithTitle("Continue"); a.addButtonWithTitle("Cancel");
        if(Number(a.runModal)!==Number($.NSAlertFirstButtonReturn))return;
        var helper=session+"/Install Homebrew.command";
        remove(session+"/brew-result"); remove(session+"/brew-result.tmp"); remove(session+"/brew.log");
        try {
            if(command("/bin/cp",["-p",resources+"/homebrew-bootstrap.command",helper])!==0 ||
                command("/bin/chmod",["700",helper])!==0) throw Error("Could not prepare Homebrew helper.");
            phase="brew"; runningState();
            closeButton.enabled=true; // Closing the GUI does not terminate an independent Terminal session.
            setLog("");
            statusText("Complete Homebrew in Terminal","Setup will continue automatically after successful authorization.");
            if(command("/usr/bin/open",["-a","Terminal",helper])!==0)throw Error("Could not open Terminal.");
        }catch(err){finish(false,String(err));}
    }
    function start() {
        if(phase==="done"){if(!openPath(home+"/Applications/Stemulate.app"))alert("Could not open Stemulate","Open it from your personal Applications folder.");return;}
        if(phase==="installing" || phase==="brew")return;
        mode=modeForIndex(eligible,Number(select.indexOfSelectedItem));
        progress.maxValue=mode==="update"?3:6; progress.doubleValue=0;
        if(mode==="force"){
            var confirm=$.NSAlert.alloc.init;
            confirm.messageText=$("Force clean installation?");
            confirm.informativeText=$("A new isolated Python environment and fresh model downloads will be created. Old separated-stem caches will not be reused. Recognized running or paused Stemulate processes will be stopped; unfinished transcription work may be lost. Original recordings, completed projects, settings and previous installations remain on disk. Allow several GB of free space.");
            confirm.addButtonWithTitle("Force install"); confirm.addButtonWithTitle("Cancel");
            if(Number(confirm.runModal)!==Number($.NSAlertFirstButtonReturn))return;
        }
        if(mode!=="update" && !manager.isExecutableFileAtPath("/opt/homebrew/bin/brew")){
            startBootstrap();
        }else startEngine();
    }
    function poll() {
        try {
            if(phase==="brew"){
                setLog(tail(session+"/brew.log"));
                var br=read(session+"/brew-result").trim();
                if(br){
                    if(br==="0" && manager.isExecutableFileAtPath("/opt/homebrew/bin/brew"))startEngine();
                    else finish(false,"Homebrew did not finish. Check the Terminal output, then retry.");
                }
                return;
            }
            if(phase!=="installing")return;
            var log=tail(session+"/setup.log");setLog(log);
            var info=stageFromLog(log,mode,step);step=info.step;
            progress.doubleValue=Math.max(0,step-1);
            statusText(info.label,step?"Step "+step+" of "+info.total+" · elapsed time depends on downloads and model checks.":"Preparing the installer.");
            var result=read(session+"/result").trim();
            if(result!==""){
                finish(result==="0",result==="0"?"":"Installer exited with status "+result+". Review the details and retry.");
            }else if(task && !task.isRunning){
                // Wrapper should always write a result. Missing status must never look successful.
                finish(false,"Setup ended without a completion record. See the installation logs.");
            }
        } catch(err){
            statusText("Checking installer status","The installation may still be running. See the saved log. "+String(err));
        }
    }
    function canClose() {
        if(phase==="installing"){
            statusText("Installation is still running","Wait for the engine to finish so rollback and validation can complete.");
            return false;
        }
        return true;
    }

    ObjC.registerSubclass({name:"StemulateSetupController",protocols:["NSWindowDelegate","NSApplicationDelegate"],methods:{
        "install:":{types:["void",["id"]],implementation:function(){start();}},
        "modeChanged:":{types:["void",["id"]],implementation:function(){chooseMode();}},
        "showLogs:":{types:["void",["id"]],implementation:function(){openPath(session);}},
        "closeSetup:":{types:["void",["id"]],implementation:function(){if(canClose())app.terminate(null);}},
        "tick:":{types:["void",["id"]],implementation:function(){poll();}},
        "windowShouldClose:":function(){return canClose();},
        "windowWillClose:":function(){app.terminate(null);},
        "applicationShouldTerminate:":function(){return canClose()?$.NSTerminateNow:$.NSTerminateCancel;}
    }});
    controller=$.StemulateSetupController.alloc.init;
    app.delegate=controller;
    window=$.NSWindow.alloc.initWithContentRectStyleMaskBackingDefer($.NSMakeRect(0,0,720,570),
        $.NSTitledWindowMask|$.NSClosableWindowMask|$.NSMiniaturizableWindowMask,$.NSBackingStoreBuffered,false);
    window.title=$("Stemulate Setup 0.1.11");
    window.releasedWhenClosed=false;window.delegate=controller;
    window.center;
    text(26,514,668,34,"Install Stemulate",28,true);
    text(28,472,664,38,"Local audio transcription · Apple Silicon Mac\nInstall for this account without changing your existing music projects.",13,false,$.NSColor.secondaryLabelColor);
    text(28,439,116,22,"Setup mode",13,true);
    select=$.NSPopUpButton.alloc.initWithFramePullsDown($.NSMakeRect(145,433,548,30),false);
    if(eligible)select.addItemWithTitle("Quick offline update from 0.1.10");
    select.addItemWithTitle("Full install / repair (dependencies and AI models)");
    select.addItemWithTitle("Force clean install / repair (fresh environment and stem cache)");
    select.target=controller;select.action="modeChanged:";window.contentView.addSubview(select);
    text(28,408,664,20,"Destination: ~/Applications/Stemulate.app",12,false,$.NSColor.secondaryLabelColor);
    status=text(28,363,628,30,"Ready to install",18,true);
    spinner=$.NSProgressIndicator.alloc.initWithFrame($.NSMakeRect(670,366,20,20));
    spinner.style=$.NSProgressIndicatorStyleSpinning;spinner.displayedWhenStopped=false;window.contentView.addSubview(spinner);
    detail=text(28,321,664,38,"",12,false,$.NSColor.secondaryLabelColor);
    progress=$.NSProgressIndicator.alloc.initWithFrame($.NSMakeRect(28,298,664,18));
    progress.indeterminate=false;progress.minValue=0;progress.maxValue=6;window.contentView.addSubview(progress);
    text(28,267,664,20,"Installation details",13,true);
    var scroll=$.NSScrollView.alloc.initWithFrame($.NSMakeRect(28,61,664,202));
    scroll.hasVerticalScroller=true;scroll.autohidesScrollers=true;scroll.borderType=$.NSBezelBorder;
    logView=$.NSTextView.alloc.initWithFrame($.NSMakeRect(0,0,644,202));
    logView.editable=false;logView.selectable=true;
    logView.font=$.NSFont.userFixedPitchFontOfSize(11);
    logView.verticallyResizable=true;logView.horizontallyResizable=false;
    logView.autoresizingMask=$.NSViewWidthSizable;
    logView.textContainer.widthTracksTextView=true;
    scroll.documentView=logView;window.contentView.addSubview(scroll);
    logs=button(28,17,120,"Open logs","showLogs:");
    closeButton=button(439,17,96,"Close","closeSetup:");
    install=button(542,17,150,"Install Stemulate","install:");
    window.defaultButtonCell=install.cell;
    // App menu allows Cmd-Q but shares the same transaction guard.
    var menu=$.NSMenu.alloc.init, item=$.NSMenuItem.alloc.init, appmenu=$.NSMenu.alloc.init;
    var quit=$.NSMenuItem.alloc.initWithTitleActionKeyEquivalent("Quit Stemulate Setup","closeSetup:","q");
    quit.target=controller;appmenu.addItem(quit);item.submenu=appmenu;menu.addItem(item);app.mainMenu=menu;
    chooseMode();
    if(prior && !eligible) setLog("Detected installed Stemulate "+prior+". Choose full install / repair or force clean install to continue.");
    else setLog("Setup checks will appear here after you click Install or Update.");
    timer=$.NSTimer.scheduledTimerWithTimeIntervalTargetSelectorUserInfoRepeats(0.75,controller,"tick:",null,true);
    window.makeKeyAndOrderFront(null);
    app.activateIgnoringOtherApps(true);
    app.run;
}

if (typeof module !== "undefined" && module.exports) module.exports={stageFromLog:stageFromLog,modeForIndex:modeForIndex};
