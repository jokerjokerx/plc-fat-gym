(* 参考实现：三级串联传送带逆序启动、顺序延时停机、堵塞急停与报警锁存 *)
PROGRAM Main
VAR_INPUT
    Start : BOOL;
    Stop : BOOL;
    JamSensor : BOOL;
    Reset : BOOL;
END_VAR
VAR_OUTPUT
    Belt3 : BOOL;
    Belt2 : BOOL;
    Belt1 : BOOL;
    Alarm : BOOL;
    Running : BOOL;
END_VAR
VAR
    State : INT := 0;
    OldState : INT := 0;
    tStartB2 : TON;
    tStartB1 : TON;
    tStopB2 : TON;
    tStopB3 : TON;
END_VAR
    (*
        状态定义：
          0 = 待机全停
          1 = 逆序启动第1级：Belt3 运行，等待 40ms 启动 Belt2
          2 = 逆序启动第2级：Belt3/Belt2 运行，等待 40ms 启动 Belt1
          3 = 全线运行：Belt3/Belt2/Belt1 全部运行，Running=TRUE
          4 = 顺序停机第1级：Belt1 已停，等待 30ms 停 Belt2
          5 = 顺序停机第2级：Belt1/Belt2 已停，等待 30ms 停 Belt3
          6 = 堵塞报警锁存：三条皮带全停，Alarm=TRUE
    *)
    OldState := State;

    (* 堵塞急停最高优先级：立即进入报警锁存态；仅 JamSensor=FALSE 且 Reset=TRUE 才退出 *)
    IF JamSensor THEN
        State := 6;
    ELSIF State = 6 THEN
        IF Reset THEN
            State := 0;
        END_IF;
    ELSE
        (* 待机启动：Stop 优先，报警锁存期间（进入不到本分支）已屏蔽 *)
        IF (State = 0) AND Start AND NOT Stop THEN
            State := 1;
        END_IF;

        (* 启动或运行过程中收到 Stop：中止启动并进入顺序停机 *)
        IF Stop AND ((State = 1) OR (State = 2) OR (State = 3)) THEN
            IF State = 1 THEN
                State := 5;  (* 仅 Belt3 在运行，直接进入仅剩 Belt3 的排空阶段 *)
            ELSE
                State := 4;  (* Belt1 立即停止，先排空 Belt2 *)
            END_IF;
        END_IF;
    END_IF;

    (* 四个延时定时器：仅在对应状态且非故障时计时 *)
    tStartB2(IN := (State = 1), PT := T#40ms);
    tStartB1(IN := (State = 2), PT := T#40ms);
    tStopB2(IN := (State = 4), PT := T#30ms);
    tStopB3(IN := (State = 5), PT := T#30ms);

    (* 到达延时阈值后推进状态 *)
    IF State = 1 THEN
        IF tStartB2.Q THEN State := 2; END_IF;
    ELSIF State = 2 THEN
        IF tStartB1.Q THEN State := 3; END_IF;
    ELSIF State = 4 THEN
        IF tStopB2.Q THEN State := 5; END_IF;
    ELSIF State = 5 THEN
        IF tStopB3.Q THEN State := 0; END_IF;
    END_IF;

    (* 状态推进当拍立即重触发下一级定时器，使各级延时严格等于 PT *)
    IF (State = 2) AND (OldState = 1) THEN
        tStartB1(IN := TRUE, PT := T#40ms);
    ELSIF (State = 5) AND (OldState = 4) THEN
        tStopB3(IN := TRUE, PT := T#30ms);
    END_IF;

    (* 输出映射：各状态对应的皮带运行组合 *)
    Belt3 := (State = 1) OR (State = 2) OR (State = 3) OR (State = 4) OR (State = 5);
    Belt2 := (State = 2) OR (State = 3) OR (State = 4);
    Belt1 := (State = 3);
    Running := (State = 3);
    Alarm := (State = 6);
END_PROGRAM
