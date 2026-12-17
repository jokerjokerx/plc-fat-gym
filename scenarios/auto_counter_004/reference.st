(* 参考实现：R_TRIG 上升沿检测 + CTU 计数器、满批停计与复位优先 *)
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
    (* 上升沿检测：持续高电平只产生一个单扫描脉冲 *)
    rEdge(CLK := SensorPulse);

    (* CTU：Reset 优先清零；CU 受使能、复位与未满批三重门控；PV 跟随 TargetCount *)
    cUp(CU := rEdge.Q AND Enable AND NOT Reset AND NOT BatchFull, R := Reset, PV := TargetCount);

    Count := cUp.CV;

    (* 满批锁存：仅在 TargetCount>0 且 Count 达到目标时置位；Reset 优先清除 *)
    IF Reset THEN
        BatchFull := FALSE;
    ELSIF (TargetCount > 0) AND (Count >= TargetCount) THEN
        BatchFull := TRUE;
    END_IF;

    (* 运行指示：使能且未满批 *)
    Running := Enable AND NOT BatchFull;
END_PROGRAM
