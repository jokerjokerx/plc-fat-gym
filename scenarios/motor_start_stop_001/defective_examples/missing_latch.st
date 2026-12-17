(* 缺陷样本：缺少自锁保持回路，Motor 直接跟随 Start 电平 *)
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
    IF EStop THEN
        Fault := TRUE;
    END_IF;

    IF Reset AND NOT EStop THEN
        Fault := FALSE;
    END_IF;

    (* 缺陷：没有 RunLatch，Start 释放后 Motor 立即为 FALSE *)
    Motor := Start AND NOT Stop AND NOT EStop AND NOT Fault;
END_PROGRAM
