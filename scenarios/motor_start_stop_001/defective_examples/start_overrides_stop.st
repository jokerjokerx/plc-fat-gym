(* 缺陷样本：启动分支未检查 Stop，Start 优先于 Stop *)
PROGRAM Main
VAR_INPUT
    Start : BOOL;
    Stop : BOOL;
    EStop : BOOL;
    Reset : BOOL;
END_VAR
VAR_OUTPUT
    Motor : BOOL;
    Fault : BOOL;
END_VAR
VAR
    RunLatch : BOOL;
END_VAR
    IF EStop THEN
        Fault := TRUE;
        RunLatch := FALSE;
    END_IF;

    IF Reset AND NOT EStop THEN
        Fault := FALSE;
    END_IF;

    IF Stop THEN
        RunLatch := FALSE;
    END_IF;

    (* 缺陷：启动条件缺少 NOT Stop，启停同按时启动覆盖停止 *)
    IF Start AND NOT EStop AND NOT Fault THEN
        RunLatch := TRUE;
    END_IF;

    Motor := RunLatch AND NOT EStop AND NOT Fault;
END_PROGRAM
