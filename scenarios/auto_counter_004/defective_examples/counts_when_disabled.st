(* 缺陷样本：计数门控缺少 Enable 检查，未使能时仍然计数 *)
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
    (* 缺陷：CU 未受 Enable 门控 *)
    cUp(CU := rEdge.Q AND NOT Reset AND NOT BatchFull, R := Reset, PV := TargetCount);
    Count := cUp.CV;

    IF Reset THEN
        BatchFull := FALSE;
    ELSIF (TargetCount > 0) AND (Count >= TargetCount) THEN
        BatchFull := TRUE;
    END_IF;

    Running := Enable AND NOT BatchFull;
END_PROGRAM
