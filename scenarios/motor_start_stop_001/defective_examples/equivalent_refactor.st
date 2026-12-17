(* 等价变异样本：自锁保持与输出安全链的布尔等价重构 *)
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
    END_IF;

    IF (NOT EStop) AND Reset THEN
        Fault := FALSE;
    END_IF;

    (* 等价改写：将 Start 置位、Stop 优先与安全链合并为单个布尔赋值 *)
    RunLatch := (RunLatch OR (Start AND NOT Stop AND NOT EStop AND NOT Fault))
        AND NOT Stop AND NOT EStop AND NOT Fault;

    Motor := NOT ((NOT RunLatch) OR EStop OR Fault);
END_PROGRAM
