(* 缺陷样本：满批后继续计数且 Running 未关闭 *)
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
    (* 缺陷：CU 未受 NOT BatchFull 门控，满批后继续超额累加 *)
    cUp(CU := rEdge.Q AND Enable AND NOT Reset, R := Reset, PV := TargetCount);
    Count := cUp.CV;

    IF Reset THEN
        BatchFull := FALSE;
    ELSIF (TargetCount > 0) AND (Count >= TargetCount) THEN
        BatchFull := TRUE;
    END_IF;

    (* 缺陷：Running 直接跟随 Enable，满批后未关闭 *)
    Running := Enable;
END_PROGRAM
