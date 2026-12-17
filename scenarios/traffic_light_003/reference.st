(* 参考实现：基于真实 TON 定时器的十字路口交通灯四相位循环状态机 *)
PROGRAM Main
VAR_INPUT
    Enable : BOOL;
    FaultMode : BOOL;
END_VAR
VAR_OUTPUT
    NS_Green : BOOL;
    NS_Yellow : BOOL;
    NS_Red : BOOL;
    EW_Green : BOOL;
    EW_Yellow : BOOL;
    EW_Red : BOOL;
    StateCode : INT;
END_VAR
VAR
    State : INT := 0;
    OldState : INT := 0;
    NextState : INT := 0;
    t1 : TON;
    t2 : TON;
    t3 : TON;
    t4 : TON;
END_VAR
    OldState := State;

    (* 模式强制：故障模式最高优先；其次禁用归全红安全态；清除故障后使能则重启至相位1 *)
    IF FaultMode THEN
        State := 9;
    ELSIF NOT Enable THEN
        State := 0;
    ELSIF (State = 0) OR (State = 9) THEN
        State := 1;
    END_IF;

    (* 四个相位各自的 TON 定时器：仅在对应相位且使能、无故障时计时 *)
    t1(IN := Enable AND NOT FaultMode AND (State = 1), PT := T#60ms);
    t2(IN := Enable AND NOT FaultMode AND (State = 2), PT := T#30ms);
    t3(IN := Enable AND NOT FaultMode AND (State = 3), PT := T#60ms);
    t4(IN := Enable AND NOT FaultMode AND (State = 4), PT := T#30ms);

    (* 定时到达后相位推进；故障/禁用时保持强制状态 *)
    NextState := State;
    IF Enable AND NOT FaultMode THEN
        CASE State OF
            1: IF t1.Q THEN NextState := 2; END_IF;
            2: IF t2.Q THEN NextState := 3; END_IF;
            3: IF t3.Q THEN NextState := 4; END_IF;
            4: IF t4.Q THEN NextState := 1; END_IF;
        END_CASE;
    END_IF;
    State := NextState;

    (* 进入新相位当拍立即起动该相位定时器，使相位持续恰为 PT *)
    IF State <> OldState THEN
        IF State = 1 THEN
            (* 只有从相位 4 经 CASE 推进到相位 1 时，t1 在本扫描上方仍处于
               IN=FALSE；从待机/故障态进入相位 1 时上方已以 IN=TRUE 调用过，
               这里不再二次调用同一个 TON，避免对调用次数敏感的运行时差异。 *)
            IF OldState = 4 THEN
                t1(IN := TRUE, PT := T#60ms);
            END_IF;
        ELSIF State = 2 THEN
            t2(IN := TRUE, PT := T#30ms);
        ELSIF State = 3 THEN
            t3(IN := TRUE, PT := T#60ms);
        ELSIF State = 4 THEN
            t4(IN := TRUE, PT := T#30ms);
        END_IF;
    END_IF;

    (* 输出映射：保证任何状态 NS_Green 与 EW_Green 互斥 *)
    StateCode := State;
    NS_Green := (State = 1);
    NS_Yellow := (State = 2) OR (State = 9);
    NS_Red := (State = 0) OR (State = 3) OR (State = 4);
    EW_Green := (State = 3);
    EW_Yellow := (State = 4) OR (State = 9);
    EW_Red := (State = 0) OR (State = 1) OR (State = 2);
END_PROGRAM
