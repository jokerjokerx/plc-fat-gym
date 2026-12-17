(* 缺陷样本：急停故障未锁存，松开 EStop 后自动清除 *)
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
        RunLatch := FALSE;
    END_IF;

    (* 缺陷：Fault 跟随 EStop 电平，没有故障锁存 *)
    Fault := EStop;

    IF Reset AND NOT EStop THEN
        Fault := FALSE;
    END_IF;

    IF Stop THEN
        RunLatch := FALSE;
    END_IF;

    IF Start AND NOT Stop AND NOT EStop AND NOT Fault THEN
        RunLatch := TRUE;
    END_IF;

    Motor := RunLatch AND NOT EStop AND NOT Fault;
END_PROGRAM
