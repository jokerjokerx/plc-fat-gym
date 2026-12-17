(* 参考实现：电机启停、自锁保持、停止优先与急停故障锁存 *)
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
    (* 急停最高优先级：立即断开自锁并锁存故障 *)
    IF EStop THEN
        Fault := TRUE;
        RunLatch := FALSE;
    END_IF;

    (* 故障复位：仅当急停已释放且按下 Reset 时清除 *)
    IF Reset AND NOT EStop THEN
        Fault := FALSE;
    END_IF;

    (* 停止优先：先断开自锁 *)
    IF Stop THEN
        RunLatch := FALSE;
    END_IF;

    (* 启动与自锁：无停止、无急停、无故障时置位并保持 *)
    IF Start AND NOT Stop AND NOT EStop AND NOT Fault THEN
        RunLatch := TRUE;
    END_IF;

    (* 输出：自锁状态与安全链与运算 *)
    Motor := RunLatch AND NOT EStop AND NOT Fault;
END_PROGRAM
