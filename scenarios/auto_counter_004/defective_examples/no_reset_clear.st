(* 缺陷样本：Reset 只清除 Count，未清除 BatchFull *)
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

    (* 缺陷：BatchFull 只置位不清除 *)
    IF (TargetCount > 0) AND (Count >= TargetCount) THEN
        BatchFull := TRUE;
    END_IF;

    Running := Enable AND NOT BatchFull;
END_PROGRAM
