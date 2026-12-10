from pymodbus.server import StartTcpServer
from pymodbus.datastore import ModbusSequentialDataBlock, ModbusDeviceContext, ModbusServerContext

register_awal = [85, 1, 42, 0]
store = ModbusDeviceContext(hr=ModbusSequentialDataBlock(1, register_awal))
context = ModbusServerContext(devices=store, single=True)

print("PLC Simulator nyala di port 5020...")
StartTcpServer(context=context, address=("0.0.0.0", 5020))