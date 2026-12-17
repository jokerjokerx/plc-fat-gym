(* 缺陷样本：电平触发计数，SensorPulse 持续高电平时每扫描周期累加 *)
PROGRAM Main
VAR_INPUT
    Enable : BOOL;
    SensorPulse : BOOL;
    Reset : BOOL;
    TargetCount : INT;
END_VAR
VAR_OUTPUT
    Count : INT;
    BatchFull : BOOL;
    Running : BOOL;
END_VAR
    IF Reset THEN
        Count := 0;
        BatchFull := FALSE;
    ELSE
        (* 缺陷：没有 R_TRIG，按电平计数 *)
        IF Enable AND SensorPulse AND NOT BatchFull THEN
            Count := Count + 1;
        END_IF;
        IF (TargetCount > 0) AND (Count >= TargetCount) THEN
            BatchFull := TRUE;
        END_IF;
    END_IF;
    Running := Enable AND NOT BatchFull;
END_PROGRAM
