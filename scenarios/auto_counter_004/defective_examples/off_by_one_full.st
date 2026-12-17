(* 缺陷样本：满批判定使用 Count > TargetCount，达到目标当拍不置位满批 *)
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
VAR
    rEdge : R_TRIG;
    cUp : CTU;
END_VAR
    rEdge(CLK := SensorPulse);
    cUp(CU := rEdge.Q AND Enable AND NOT Reset AND NOT BatchFull, R := Reset, PV := TargetCount);
    Count := cUp.CV;

    IF Reset THEN
        BatchFull := FALSE;
    (* 缺陷：差一比较，应为 Count >= TargetCount *)
    ELSIF (TargetCount > 0) AND (Count > TargetCount) THEN
        BatchFull := TRUE;
    END_IF;

    Running := Enable AND NOT BatchFull;
END_PROGRAM
