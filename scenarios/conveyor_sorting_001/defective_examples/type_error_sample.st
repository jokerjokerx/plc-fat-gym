(* 缺陷样本：把 BOOL 类型 MetalSensor 赋给 INT 变量 CountA，编译阶段类型检查报错 *)
PROGRAM Main
VAR_INPUT
    Start : BOOL;
    Stop : BOOL;
    PartSensor : BOOL;
    MetalSensor : BOOL;
    SensorFault : BOOL;
    FaultReset : BOOL;
END_VAR
VAR_OUTPUT
    Conveyor : BOOL;
    DiverterA : BOOL;
    DiverterB : BOOL;
    CountA : INT;
    CountB : INT;
    TotalCount : INT;
    FaultAlarm : BOOL;
END_VAR
VAR
    Run : BOOL;
    partEdge : R_TRIG;
    divPulse : TON;
    NewPart : BOOL;
    PulseOn : BOOL;
END_VAR
    IF SensorFault THEN
        Run := FALSE;
        FaultAlarm := TRUE;
        DiverterA := FALSE;
        DiverterB := FALSE;
    ELSIF FaultReset THEN
        FaultAlarm := FALSE;
    END_IF;

    IF Stop THEN
        Run := FALSE;
        DiverterA := FALSE;
        DiverterB := FALSE;
    ELSIF Start AND NOT Stop AND NOT FaultAlarm AND NOT SensorFault THEN
        Run := TRUE;
    END_IF;

    NewPart := FALSE;
    partEdge(CLK := PartSensor);
    IF Run AND NOT SensorFault AND NOT FaultAlarm AND partEdge.Q THEN
        NewPart := TRUE;
        IF MetalSensor THEN
            DiverterA := TRUE;
            DiverterB := FALSE;
            (* 缺陷：BOOL 赋给 INT 变量，类型不匹配 *)
            CountA := MetalSensor;
        ELSE
            DiverterB := TRUE;
            DiverterA := FALSE;
            CountB := CountB + 1;
        END_IF;
    END_IF;

    IF NewPart THEN
        divPulse(IN := FALSE, PT := T#40ms);
    END_IF;
    PulseOn := DiverterA OR DiverterB;
    divPulse(IN := PulseOn, PT := T#40ms);
    IF divPulse.Q THEN
        DiverterA := FALSE;
        DiverterB := FALSE;
    END_IF;

    Conveyor := Run;
    TotalCount := CountA + CountB;
END_PROGRAM
