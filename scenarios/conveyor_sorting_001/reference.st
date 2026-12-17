(* 参考实现：自动化分拣传送带综合控制（R_TRIG 边沿识别 + TON T#40ms 推杆脉冲 + 故障锁存复位） *)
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
    (* 1. 传感器故障最高优先级：立即停带、关闭推杆并锁存报警 *)
    IF SensorFault THEN
        Run := FALSE;
        FaultAlarm := TRUE;
        DiverterA := FALSE;
        DiverterB := FALSE;
    ELSIF FaultReset THEN
        (* 仅 SensorFault=FALSE 时 FaultReset 才清除报警锁存 *)
        FaultAlarm := FALSE;
    END_IF;

    (* 2. 启停自锁：Stop 优先于 Start；故障报警锁存期间禁止启动 *)
    IF Stop THEN
        Run := FALSE;
        DiverterA := FALSE;
        DiverterB := FALSE;
    ELSIF Start AND NOT Stop AND NOT FaultAlarm AND NOT SensorFault THEN
        Run := TRUE;
    END_IF;

    (* 3. 仅运行且无故障时，R_TRIG 捕获 PartSensor 上升沿并立即分类计数 *)
    NewPart := FALSE;
    partEdge(CLK := PartSensor);
    IF Run AND NOT SensorFault AND NOT FaultAlarm AND partEdge.Q THEN
        NewPart := TRUE;
        IF MetalSensor THEN
            DiverterA := TRUE;
            DiverterB := FALSE;
            CountA := CountA + 1;
        ELSE
            DiverterB := TRUE;
            DiverterA := FALSE;
            CountB := CountB + 1;
        END_IF;
    END_IF;

    (* 4. 分拣推杆 TON 脉冲：每检测到新物料都重新起算 40ms，保持后自动复位 *)
    IF NewPart THEN
        divPulse(IN := FALSE, PT := T#40ms);
    END_IF;
    PulseOn := DiverterA OR DiverterB;
    divPulse(IN := PulseOn, PT := T#40ms);
    IF divPulse.Q THEN
        DiverterA := FALSE;
        DiverterB := FALSE;
    END_IF;

    (* 5. 输出映射：TotalCount 始终保持 CountA + CountB *)
    Conveyor := Run;
    TotalCount := CountA + CountB;
END_PROGRAM
